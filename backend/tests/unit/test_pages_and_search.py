"""Pages and search results lose contact details before anything else sees them."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from tavily import errors

from app.config import Settings, get_settings
from app.sources.fetcher import Fetched
from app.sources.page import read_page
from app.sources.publishers import canonical_url, is_ignored, publisher_of, registrable_domain
from app.sources.search import SavedSearch, SearchError, TavilySearch, search_provider

PAGE = """
<html><head><title>Orbit Solar | Hanamkonda</title>
<meta property="article:modified_time" content="2026-03-04T10:00:00+05:30">
<script>var phone='9000000001'</script></head>
<body><nav><a href="/contact-us">Contact</a><a href="/about?x=1">About us</a><a href="https://wa.me/919000000001">Chat</a>
<a href="https://elsewhere.example/about">Partner</a><a href="/brochure-contact.pdf">PDF</a></nav>
<div><p>We install rooftop solar in Hanamkonda.</p><p>We install rooftop solar in Hanamkonda.</p></div>
<div>Contact person: Test Name</div><div>Name: Mr. Example Person, Manager</div>
<footer>Call +91 90000 00001 or write to info@orbit.example<br>
H.No 1-2-3, Hanamkonda 506001 &copy;</footer></body></html>
"""


def page(html: str = PAGE, url: str = "https://www.orbit.example/") -> Any:
    return read_page(Fetched(url, "text/html", html.encode(), "utf-8"))


def test_page_text_is_plain_and_has_no_contact_details() -> None:
    result = page()
    text = result.document.text
    assert text.count("We install rooftop solar in Hanamkonda.") == 1
    assert result.document.title == "Orbit Solar | Hanamkonda" and result.document.title not in text
    assert "H.No 1-2-3, Hanamkonda 506001" in text
    for private in ("90000", "9000000001", "info@", "Test Name", "Example Person"):
        assert private not in text
    assert result.document.redactions == {"phone": 1, "email": 1, "person_name": 2}


def test_page_date_and_links() -> None:
    result = page()
    assert result.published is not None and result.published.date() == date(2026, 3, 4)
    # Same site only, best first, without queries, chat links or files.
    assert result.links == ["https://www.orbit.example/contact-us", "https://www.orbit.example/about"]


@pytest.mark.parametrize("stated", ["not a date", "2999-01-01", "1999-01-01"])
def test_an_impossible_date_is_no_date(stated: str) -> None:
    assert page(f'<meta property="article:published_time" content="{stated}"><p>x</p>').published is None


def test_a_page_that_needs_javascript_is_recognised() -> None:
    assert page("<title>Orbit</title><div id=root></div>").is_empty


def test_publishers() -> None:
    assert registrable_domain("www.shop.orbit.co.in") == "orbit.co.in"
    assert registrable_domain("blog.orbit.com") == "orbit.com"
    assert canonical_url("http://www.Orbit.example/about/") == canonical_url("https://orbit.example/about")
    assert not publisher_of("https://www.justdial.com/a").may_fetch
    assert publisher_of("https://telanganatoday.com/a").source_type == "news"
    # Each customer of a shared host is its own publisher.
    assert publisher_of("https://orbit.wixsite.com/home").family == "orbit.wixsite.com"
    assert is_ignored("https://staging-orbit.kinsta.cloud/")
    assert is_ignored("https://in.linkedin.com/in/somebody") and not is_ignored("https://notlinkedin.example/")


class Client:
    def __init__(self, answer: Any) -> None:
        self.answer, self.asked = answer, []

    async def search(self, query: str, **options: Any) -> Any:
        self.asked.append((query, options))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


RESULTS = {
    "usage": {"credits": 1},
    "results": [
        {
            "url": "https://orbit.example/?utm=1",
            "title": "Orbit Solar 9000000001",
            "content": "Mail info@orbit.example",
        },
        {"url": "https://www.linkedin.com/in/somebody", "title": "Somebody", "content": "Freelancer"},
        {"url": "https://wa.me/919000000001", "title": "Chat", "content": ""},
    ],
}


async def test_search_results_are_redacted_and_personal_profiles_dropped() -> None:
    client = Client(RESULTS)
    found = await TavilySearch(get_settings(), client).search("solar Warangal")
    assert [(h.url, h.title, h.text) for h in found.hits] == [
        ("https://orbit.example/", "Orbit Solar [phone removed]", "Mail [email removed]")
    ]
    assert found.credits == 1
    assert "linkedin.com" in client.asked[0][1]["exclude_domains"]


@pytest.mark.parametrize(
    ("raised", "fatal"),
    [
        (errors.InvalidAPIKeyError("x"), True),
        (errors.UsageLimitExceededError("x"), True),
        (errors.TimeoutError(30), False),
        (httpx.ConnectError("x"), False),
    ],
)
async def test_search_errors_say_whether_to_go_on(raised: Exception, fatal: bool) -> None:
    with pytest.raises(SearchError) as caught:
        await TavilySearch(get_settings(), Client(raised)).search("solar Warangal")
    assert caught.value.fatal is fatal


async def test_a_missing_key_is_explained() -> None:
    with pytest.raises(SearchError, match="TAVILY_API_KEY is not set") as caught:
        await TavilySearch(get_settings()).search("solar Warangal")
    assert caught.value.fatal


async def test_a_saved_search_costs_nothing_and_holds_no_contact_details(tmp_path: Path) -> None:
    client = Client(RESULTS)
    search = SavedSearch(TavilySearch(get_settings(), client), tmp_path / "saved")
    first, second = await search.search("solar Warangal"), await search.search("solar Warangal")
    assert (first.credits, second.credits, len(client.asked)) == (1, 0, 1)
    assert [h.text for h in first.hits] == [h.text for h in second.hits]
    (saved,) = (tmp_path / "saved").iterdir()
    assert "9000000001" not in saved.read_text() and "info@" not in saved.read_text()
    assert json.loads(saved.read_text())["query"] == "solar Warangal"


async def test_a_saved_search_leaves_out_sites_ignored_since(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    search = SavedSearch(TavilySearch(get_settings(), Client(RESULTS)), tmp_path)
    assert (await search.search("solar Warangal")).hits
    monkeypatch.setattr("app.sources.search.is_ignored", lambda url: True)
    assert (await search.search("solar Warangal")).hits == []


def test_an_empty_folder_setting_turns_saved_searches_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # The containers set it empty, because they cannot write to the developer's folder.
    monkeypatch.setenv("CLARO_SEARCH_CACHE_DIR", "")
    assert isinstance(search_provider(Settings()), TavilySearch)  # type: ignore[call-arg]
    monkeypatch.setenv("CLARO_SEARCH_CACHE_DIR", "/tmp/searches")
    assert isinstance(search_provider(Settings()), SavedSearch)  # type: ignore[call-arg]


def test_dates_without_a_zone_are_read_as_utc() -> None:
    from app.sources.page import parse_date

    assert parse_date("2026-03-04") == datetime(2026, 3, 4, tzinfo=UTC)
