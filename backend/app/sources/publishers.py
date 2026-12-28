"""Who runs a website and whether we may read it. Reads config/publishers.yaml."""

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml

from app.config import CONFIG_DIR

SourceType = Literal["official_register", "company_website", "news", "directory", "other"]
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "nic", "ac", "edu", "firm", "gen", "ind", "res"}


@dataclass(frozen=True)
class Register:
    url: str
    name: str


@dataclass(frozen=True)
class Publisher:
    name: str
    # Documents from one family never corroborate each other.
    family: str
    source_type: SourceType
    may_fetch: bool = True
    known: bool = True


@lru_cache
def _config() -> dict[str, Any]:
    return yaml.safe_load((CONFIG_DIR / "publishers.yaml").read_text())  # type: ignore[no-any-return]


def registers() -> list[Register]:
    return [Register(**entry) for entry in _config()["registers"]]


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def canonical_url(url: str) -> str:
    """The same page reached with or without www, https or a final slash."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    return f"https://{host}{parts.path.rstrip('/') or '/'}"


def registrable_domain(host: str) -> str:
    """example.co.in for shop.example.co.in."""
    parts = host.removeprefix("www.").split(".")
    size = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in _SECOND_LEVEL else 2
    return ".".join(parts[-size:])


def _covered_by(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def is_ignored(url: str) -> bool:
    return any(_covered_by(host_of(url), d) for d in _config()["ignored"])


def ignored_domains() -> list[str]:
    return list(_config()["ignored"])


def is_public_body(name: str) -> bool:
    return any(re.search(rf"\b{re.escape(body)}\b", name, re.IGNORECASE) for body in _config()["public_bodies"])


def is_shared_host(host: str) -> bool:
    return any(_covered_by(host, d) for d in _config()["shared_hosts"])


def publisher_of(url: str) -> Publisher:
    host, config = host_of(url), _config()
    groups: list[tuple[str, SourceType, bool]] = [
        ("snippet_only", "directory", False),
        ("directories", "directory", True),
        ("news", "news", True),
    ]
    for group, source_type, may_fetch in groups:
        for domain, name in config[group].items():
            if _covered_by(host, domain):
                return Publisher(name, domain, source_type, may_fetch)
    if any(_covered_by(host, d) for d in config["official"]):
        return Publisher(host, registrable_domain(host), "other")
    family = host if is_shared_host(host) else registrable_domain(host)
    return Publisher(host.removeprefix("www."), family, "other", known=False)
