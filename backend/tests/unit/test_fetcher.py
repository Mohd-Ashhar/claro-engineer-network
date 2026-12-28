"""The fetcher is polite and only ever reaches the public internet."""

import socket
from collections.abc import Callable
from typing import Any

import httpcore
import httpx
import pytest

from app.sources.fetcher import Fetcher, FetchError, PublicOnlyBackend, is_public

HTML = {"content-type": "text/html; charset=utf-8"}
ALLOW = httpx.Response(200, text="User-agent: *\nAllow: /")


class Web:
    """Answers by host and path, and remembers what was asked for."""

    def __init__(self, **pages: Any) -> None:
        self.asked: list[str] = []
        self.pages: dict[str, Any] = pages

    def __call__(self, request: httpx.Request) -> httpx.Response:
        address = f"{request.url.host}{request.url.path}"
        self.asked.append(address)
        answer = self.pages.get(address, ALLOW if address.endswith("/robots.txt") else httpx.Response(404))
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        assert isinstance(answer, httpx.Response)
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)


def fetcher(web: Callable[[httpx.Request], httpx.Response]) -> Fetcher:
    return Fetcher(httpx.AsyncClient(transport=httpx.MockTransport(web)), pause=0)


async def reason(web: Web, url: str) -> str:
    with pytest.raises(FetchError) as caught:
        await fetcher(web).fetch(url)
    return caught.value.reason


async def test_a_page_is_read_after_robots() -> None:
    web = Web(**{"example.com/a": httpx.Response(200, headers=HTML, text="<p>Hello</p>")})
    page = await fetcher(web).fetch("https://example.com/a")
    assert (page.body, page.encoding) == (b"<p>Hello</p>", "utf-8")
    assert web.asked == ["example.com/robots.txt", "example.com/a"]


@pytest.mark.parametrize(
    "robots",
    [
        httpx.Response(200, text="User-agent: *\nDisallow: /"),
        httpx.Response(200, text="User-agent: Claude-User\nDisallow: /\n\nUser-agent: *\nAllow: /"),
        httpx.Response(200, text="User-agent: *\nCrawl-delay: 120"),
        httpx.Response(403),
        httpx.Response(500),
    ],
    ids=["disallowed", "disallowed for Claude", "long delay", "robots refused", "robots broken"],
)
async def test_robots_rules_are_followed(robots: httpx.Response) -> None:
    web = Web(**{"example.com/robots.txt": robots, "example.com/a": httpx.Response(200, headers=HTML)})
    assert await reason(web, "https://example.com/a") == "robots"
    assert "example.com/a" not in web.asked


async def test_sites_that_forbid_automated_reading_are_never_contacted() -> None:
    web = Web()
    for url in ("https://www.justdial.com/x", "https://dir.indiamart.com/x", "https://www.facebook.com/x"):
        assert await reason(web, url) == "refused"
    assert web.asked == []


async def test_a_redirect_is_checked_like_any_other_address() -> None:
    web = Web(
        **{
            "example.com/a": httpx.Response(302, headers={"location": "https://other.example.net/b"}),
            "other.example.net/b": httpx.Response(200, headers=HTML, text="moved"),
            "example.com/c": httpx.Response(301, headers={"location": "https://www.justdial.com/x"}),
            "example.com/loop": httpx.Response(302, headers={"location": "/loop"}),
        }
    )
    assert (await fetcher(web).fetch("https://example.com/a")).url == "https://other.example.net/b"
    assert "other.example.net/robots.txt" in web.asked
    assert await reason(web, "https://example.com/c") == "refused"
    assert await reason(web, "https://example.com/loop") == "failed"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(403), "refused"),
        (httpx.Response(429), "refused"),
        (httpx.Response(200, headers=HTML, text="<title>Just a moment...</title>"), "refused"),
        (httpx.Response(503), "failed"),
        (httpx.ConnectTimeout("slow"), "failed"),
    ],
    ids=["forbidden", "too many requests", "human check", "server error", "no answer"],
)
async def test_a_site_that_refuses_or_fails_is_left_alone(answer: Any, expected: str) -> None:
    web = Web(**{"example.com/a": answer, "example.com/b": httpx.Response(200, headers=HTML)})
    reader = fetcher(web)
    with pytest.raises(FetchError) as first:
        await reader.fetch("https://example.com/a")
    asked = len(web.asked)
    with pytest.raises(FetchError) as second:
        await reader.fetch("https://example.com/b")
    assert first.value.reason == second.value.reason == expected
    assert len(web.asked) == asked  # The second page was never requested.


async def test_a_brief_error_is_tried_once_more() -> None:
    good = httpx.Response(200, headers=HTML, text="ok")
    web = Web(**{"example.com/a": [httpx.Response(503), good]})
    assert (await fetcher(web).fetch("https://example.com/a")).body == b"ok"


async def test_unsuitable_content_is_refused() -> None:
    web = Web(
        **{
            "example.com/pdf": httpx.Response(200, headers={"content-type": "application/pdf"}),
            "example.com/big": httpx.Response(200, headers=HTML, content=b"x" * 3_000_001),
        }
    )
    assert await reason(web, "https://example.com/pdf") == "unsupported"
    assert await reason(web, "https://example.com/big") == "unsupported"
    assert await reason(web, "ftp://example.com/x") == "unsupported"


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("8.8.8.8", True),
        ("2606:4700::1111", True),
        ("127.0.0.1", False),
        ("10.0.0.4", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),  # Cloud metadata, which can hold credentials.
        ("100.64.0.1", False),
        ("0.0.0.0", False),
        ("224.0.0.1", False),
        ("::1", False),
        ("::ffff:127.0.0.1", False),
        ("fd00::1", False),
    ],
)
def test_public_addresses(address: str, public: bool) -> None:
    assert is_public(address) is public


async def test_connections_go_only_to_addresses_that_were_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"good.example": ["8.8.8.8"], "sneaky.example": ["8.8.8.8", "127.0.0.1"], "local.example": ["10.0.0.4"]}
    connected: list[str] = []

    class Inner(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, host: str, port: int, *_: Any, **__: Any) -> Any:
            connected.append(host)

    def lookup(host: str, port: int, *_: Any, **__: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in answers[host]]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    backend = PublicOnlyBackend(Inner())
    await backend.connect_tcp("good.example", 443)
    # The checked address is used, so a second DNS answer cannot redirect the connection.
    assert connected == ["8.8.8.8"]
    for host, port in (("sneaky.example", 443), ("local.example", 443), ("good.example", 5432)):
        with pytest.raises(FetchError):
            await backend.connect_tcp(host, port)
    assert connected == ["8.8.8.8"]
