"""Reads public web pages politely and safely.

Polite: follows robots.txt, makes one request at a time to a site with a pause in
between, and stops asking a site that refuses. It never works around a refusal.
Safe: connects only to public internet addresses, whatever a link or redirect says.
"""

import asyncio
import ipaddress
import socket
import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx

from app.sources.publishers import host_of, is_ignored, publisher_of, registrable_domain

USER_AGENT = "ClaroNetworkResearch/1.0"
# Page text is read by Claude on an operator's request, so a site's rule for that counts too.
_ROBOTS_NAMES = ("ClaroNetworkResearch", "Claude-User")
_PAUSE_SECONDS = 1.0
_LONGEST_PAUSE = 10.0
_MAX_REDIRECTS = 5
_ATTEMPTS = 2
_REMEMBER_SECONDS = 900
_CHALLENGE = ("just a moment...", "attention required!", "verify you are human", "captcha", "access denied")

Reason = Literal["refused", "robots", "failed", "unsupported"]


class FetchError(Exception):
    """The page was not read. The message is shown to operators."""

    def __init__(self, reason: Reason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Fetched:
    url: str
    content_type: str
    body: bytes
    encoding: str | None


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Checks the address actually connected to, so a changed DNS answer cannot slip through."""

    def __init__(self, inner: httpcore.AsyncNetworkBackend | None = None) -> None:
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise httpcore.ConnectError("The site's address could not be found.") from exc
        addresses = [str(entry[4][0]) for entry in found]
        if port not in (80, 443) or not addresses or not all(is_public(a) for a in addresses):
            raise FetchError("refused", "The address is not a public website.")
        for address in addresses[:-1]:
            try:
                return await self._inner.connect_tcp(address, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                continue
        return await self._inner.connect_tcp(addresses[-1], port, timeout, local_address, socket_options)

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def public_client() -> httpx.AsyncClient:
    transport = httpx.AsyncHTTPTransport()
    transport._pool = httpcore.AsyncConnectionPool(  # httpx has no public setting for this.
        ssl_context=httpx.create_ssl_context(), max_connections=20, network_backend=PublicOnlyBackend()
    )
    return httpx.AsyncClient(transport=transport, follow_redirects=False, timeout=httpx.Timeout(15, connect=8))


@dataclass(frozen=True)
class _Robots:
    rules: RobotFileParser | None  # None: the site would not show its rules.
    pause: float
    read_at: float


class Fetcher:
    def __init__(self, client: httpx.AsyncClient | None = None, pause: float = _PAUSE_SECONDS) -> None:
        self._client = client or public_client()
        self._pause = pause
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._next_request: dict[str, float] = {}
        self._robots: dict[str, _Robots] = {}
        # Sites that refused or kept failing. Not asked again for a while.
        self._closed: dict[str, tuple[float, FetchError]] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(self, url: str, *, accept: str = "text/html", max_bytes: int = 3_000_000) -> Fetched:
        for _ in range(_MAX_REDIRECTS + 1):
            self._check_allowed(url)
            site = registrable_domain(host_of(url))
            async with self._locks[site]:
                self._raise_if_closed(site)
                await self._check_robots(url, site)
                response = await self._request(url, site, accept, max_bytes)
            if isinstance(response, Fetched):
                return response
            url = response
        raise FetchError("failed", "The page redirects too many times.")

    @staticmethod
    def _check_allowed(url: str) -> None:
        if urlsplit(url).scheme not in ("http", "https") or not host_of(url):
            raise FetchError("unsupported", "This is not a web page address.")
        if is_ignored(url) or not publisher_of(url).may_fetch:
            raise FetchError("refused", "This site does not allow automated reading.")

    def _raise_if_closed(self, site: str) -> None:
        until, error = self._closed.get(site, (0.0, None))
        if error is not None and time.monotonic() < until:
            raise error

    def _close(self, site: str, error: FetchError) -> FetchError:
        self._closed[site] = (time.monotonic() + _REMEMBER_SECONDS, error)
        return error

    async def _check_robots(self, url: str, site: str) -> None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        known = self._robots.get(origin)
        if known is None or time.monotonic() - known.read_at > _REMEMBER_SECONDS:
            known = self._robots[origin] = await self._read_robots(origin, site)
        if known.rules is None:
            raise FetchError("robots", "The site's robots.txt could not be read, so the page was left alone.")
        if not all(known.rules.can_fetch(name, url) for name in _ROBOTS_NAMES):
            raise FetchError("robots", "The site's robots.txt does not allow this page to be read.")
        if known.pause > _LONGEST_PAUSE:
            raise FetchError("robots", "The site asks for longer pauses than a research run can keep.")

    async def _read_robots(self, origin: str, site: str) -> _Robots:
        rules, url = RobotFileParser(), f"{origin}/robots.txt"
        for _ in range(_MAX_REDIRECTS):
            try:
                status, headers, body = await self._get(url, site, "text/plain", 500_000)
            except httpx.HTTPError as exc:
                raise self._close(site, FetchError("failed", "The site did not respond.")) from exc
            if status in (301, 302, 303, 307, 308) and "location" in headers:
                url = urljoin(url, headers["location"])
                continue
            break
        if status in (401, 403) or status >= 500 or status == 429:
            return _Robots(None, self._pause, time.monotonic())
        rules.parse(body.decode("utf-8", "replace").splitlines() if status == 200 else [])
        delays = [float(d) for name in _ROBOTS_NAMES if (d := rules.crawl_delay(name))]
        return _Robots(rules, max([self._pause, *delays]), time.monotonic())

    async def _request(self, url: str, site: str, accept: str, max_bytes: int) -> Fetched | str:
        """The page, or the address it redirects to."""
        pause = self._robots[f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"].pause
        for attempt in range(1, _ATTEMPTS + 1):
            last = attempt == _ATTEMPTS
            try:
                status, headers, body = await self._get(url, site, accept, max_bytes, pause)
            except httpx.HTTPError as exc:
                if last:
                    raise self._close(site, FetchError("failed", "The site did not respond.")) from exc
                continue
            if status in (301, 302, 303, 307, 308) and "location" in headers:
                return urljoin(url, headers["location"])
            if status in (401, 403, 451):
                raise self._close(site, FetchError("refused", f"The site refused automated reading (status {status})."))
            if status == 429:
                raise self._close(site, FetchError("refused", "The site asked us to slow down, so we stopped."))
            if status >= 500:
                if last:
                    raise self._close(site, FetchError("failed", f"The site returned an error (status {status})."))
                continue
            if status != 200:
                raise FetchError("failed", f"The page is not available (status {status}).")
            content_type = headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type != accept and not (accept == "text/html" and content_type == "application/xhtml+xml"):
                raise FetchError("unsupported", f"The address returns {content_type or 'an unknown type'}, not a page.")
            if accept == "text/html" and _is_challenge(body):
                raise self._close(site, FetchError("refused", "The site asks visitors to prove they are human."))
            return Fetched(url, content_type, body, httpx.Response(200, headers=headers).charset_encoding)
        raise AssertionError("unreachable")

    async def _get(
        self, url: str, site: str, accept: str, max_bytes: int, pause: float | None = None
    ) -> tuple[int, httpx.Headers, bytes]:
        await asyncio.sleep(max(0.0, self._next_request.get(site, 0.0) - time.monotonic()))
        try:
            headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Language": "en-IN,en"}
            async with self._client.stream("GET", url, headers=headers) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > max_bytes:
                        raise FetchError("unsupported", "The page is too large to read.")
                return response.status_code, response.headers, bytes(body)
        finally:
            self._next_request[site] = time.monotonic() + (self._pause if pause is None else pause)


def _is_challenge(body: bytes) -> bool:
    """A short page that only asks the visitor to prove they are human."""
    if len(body) > 60_000:
        return False
    head = body[:6000].decode("utf-8", "replace").lower()
    title = head.partition("<title>")[2].partition("</title>")[0]
    return any(mark in title for mark in _CHALLENGE)
