"""A stand-in for the model. Business names and places in tests are fictional or generic."""

import asyncio
import json
from collections.abc import Callable, Generator, Sequence
from datetime import date
from typing import Any

import httpx

from app.graph.contracts import (
    QUERY_CATEGORIES,
    BusinessOnPage,
    CampaignDraft,
    EvidenceReading,
    Finding,
    GroupOffers,
    MessageDraft,
    OfferPlan,
    PageReading,
    ParsedGoal,
    PlaceOnPage,
    PlannedQuery,
    ProposedOffer,
    QueryDraft,
    SameBusiness,
)
from app.graph.runtime import Dependencies
from app.llm.base import LLMResult, Tool, ToolAnswer, ToolRequest, Turn, Usage
from app.services.entity_resolution import address_key
from app.services.redaction import RedactedDocument, redact_document
from app.sources.fetcher import Fetcher
from app.sources.search import SearchResults
from app.sources.tgredco import RegisterList, RegisterRow

USAGE = Usage(input_tokens=1000, output_tokens=200)


def parsed_goal(**changes: Any) -> ParsedGoal:
    values: dict[str, Any] = {
        "is_partner_search": True,
        "places_named": ["Warangal"],
        "target_count": 20,
        "categories": ["solar_contractor"],
        "requirements": ["reliable"],
    }
    return ParsedGoal(**{**values, **changes})


def query_draft() -> QueryDraft:
    topics = {
        "solar_epc": ["solar EPC company Warangal", "ground mounted power plant builder Hanamkonda"],
        "solar_installer": ["rooftop solar installer Hanamkonda", "home solar panel fitting Kazipet"],
        "solar_maintenance": ["solar panel cleaning service Warangal", "inverter repair Hanamkonda"],
        "equipment_installer": ["solar water pump dealer Narsampet", "solar water heater fitting Warangal"],
        "government_empanelled": ["TGREDCO empanelled vendors Telangana", "PM Surya Ghar vendor Warangal"],
        "business_directory": ["renewable energy businesses directory Warangal", "solar shops listing Hanamkonda"],
    }
    assert set(topics) == set(QUERY_CATEGORIES)
    return QueryDraft(
        queries=[PlannedQuery(query=q, category=c, reason="test") for c, qs in topics.items() for q in qs]  # type: ignore[arg-type]
    )


def proposed_offer(offer_type: Any = "referral_bonus", reward: int = 300, people: int = 10) -> ProposedOffer:
    return ProposedOffer(
        offer_type=offer_type,
        description="A one-time benefit once the registration is confirmed.",
        reward_per_engineer=reward,
        target_participants=people,
        conditions=["works_in_area", "registration_confirmed"],
    )


def campaign_draft(**changes: Any) -> CampaignDraft:
    values: dict[str, Any] = {
        "campaign_name": "Partners for rooftop solar",
        "angle": "Local installers join one network.",
        "value_proposition": "A referral bonus for each confirmed engineer.",
        "target_audience": "Businesses that install solar systems.",
        "objective": "Register 10 engineers.",
        "why_this_group": "Sources say that these businesses install solar systems.",
        "why_these_offers": "A referral bonus reaches their engineers.",
        "offers": [proposed_offer()],
        "english": MessageDraft(
            first_message="Claro Energy invites you to its network. Get ₹300 for each engineer. Register: {link}",
            follow_up="A short reminder about our invitation. Register here: {link}",
            invitation="Welcome. Please fill in the form to join the network.",
        ),
        "telugu": MessageDraft(
            first_message="Claro Energy మిమ్మల్ని ఆహ్వానిస్తోంది. ప్రతి ఇంజనీర్‌కు ₹300 పొందండి. నమోదు: {link}",
            follow_up="మా ఆహ్వానం గురించి ఒక చిన్న గుర్తు. ఇక్కడ నమోదు చేసుకోండి: {link}",
            invitation="స్వాగతం. నెట్‌వర్క్‌లో చేరడానికి ఈ ఫారం నింపండి.",
        ),
    }
    return CampaignDraft(**{**values, **changes})


def offer_plan(**changes: Any) -> OfferPlan:
    """One offer for each group. Only the contractors get the cash that the test messages mention."""
    main = {
        "established_epc": "training_support",
        "small_contractors": "referral_bonus",
        "independent_engineering": "joining_kit",
        **changes,
    }
    return OfferPlan(
        groups=[GroupOffers(group=g, main_offer=o, second_offer=None, reason="It suits them.") for g, o in main.items()]  # type: ignore[arg-type]
    )


def campaign_for(prompt: str, *, reward: int = 300, people: int = 10, **changes: Any) -> CampaignDraft:
    """A campaign with the offers that the prompt asks for."""
    planned = [o["offer_type"] for o in json.loads(prompt.split("\n", 1)[1].split("\n\n")[0])["offers"]]
    draft = campaign_draft(**{"offers": [proposed_offer(kind, reward, people) for kind in planned], **changes})
    if "referral_bonus" not in planned:
        for message, instead in ((draft.english, "a kit"), (draft.telugu, "కిట్")):
            if message:
                message.first_message = message.first_message.replace("₹300", instead)
    return draft


class FakeLLM:
    """Replies by schema. A reply may be a value, an exception, or a function returning either.

    A function gets the documents of the question, or the prompt if there are none.
    """

    def __init__(self, **replies: Any) -> None:
        self.replies: dict[str, Any] = {
            "ParsedGoal": parsed_goal(),
            "QueryDraft": query_draft(),
            "PageReading": read_page_text,
            "EvidenceReading": read_evidence,
            "OfferPlan": offer_plan(),
            "CampaignDraft": campaign_for,
            **replies,
        }
        self.calls: list[str] = []
        self.prompts: list[str] = []
        self.documents: list[RedactedDocument] = []
        self.shown: dict[str, list[RedactedDocument]] = {}
        self.hold: dict[str, asyncio.Event] = {}
        self.reached: dict[str, asyncio.Event] = {}

    async def structured(
        self, *, prompt: str, schema: type[Any], documents: Sequence[RedactedDocument] = (), **_: Any
    ) -> LLMResult[Any]:
        name = schema.__name__
        await self._asked(name, prompt, documents)
        reply = self.replies[name]
        if isinstance(reply, Callable):  # type: ignore[arg-type]
            reply = reply(documents or prompt)
        if isinstance(reply, Exception):
            raise reply
        return LLMResult(data=reply, model="claude-haiku-5-5", usage=USAGE)

    async def _asked(self, name: str, prompt: str, documents: Sequence[RedactedDocument]) -> None:
        self.calls.append(name)
        self.prompts.append(prompt)
        self.documents += documents
        self.shown.setdefault(name, []).extend(documents)
        if name in self.reached:
            self.reached[name].set()
        if name in self.hold:
            await self.hold[name].wait()

    def converse(
        self,
        *,
        prompt: str,
        schema: type[Any],
        tools: Sequence[Tool],
        documents: Sequence[RedactedDocument] = (),
        **_: Any,
    ) -> "FakeConversation":
        return FakeConversation(self, schema.__name__, prompt, documents, {t.name: t for t in tools})


# Yields the tools it wants, is sent the answers, and returns the final reading.
Script = Generator[list[tuple[str, dict[str, Any]]], list[ToolAnswer], EvidenceReading]


class FakeConversation:
    """Follows a script: a function of the prompt and the documents."""

    def __init__(
        self, llm: FakeLLM, name: str, prompt: str, documents: Sequence[RedactedDocument], tools: dict[str, Tool]
    ) -> None:
        self._llm, self._name, self._prompt, self._documents, self._tools = llm, name, prompt, documents, tools
        self._script: Script | None = None
        self._answers: list[ToolAnswer] = []

    async def reply(self, *, tools_allowed: bool) -> Turn[Any]:
        await self._llm._asked(self._name, self._prompt, self._documents if self._script is None else ())
        reply = self._llm.replies[self._name]
        if isinstance(reply, Exception):
            raise reply
        try:
            if self._script is None:
                self._script = reply(self._prompt, self._documents)
                wanted = next(self._script)
            else:
                wanted = self._script.send(self._answers)
        except StopIteration as done:
            return Turn(data=done.value, requests=[], model="claude-haiku-5-5", usage=USAGE)
        assert tools_allowed, "the model was not allowed to ask for tools"
        requests = [
            ToolRequest(f"call_{n}", tool, self._tools[tool].arguments.model_validate(arguments))
            for n, (tool, arguments) in enumerate(wanted)
        ]
        return Turn(data=None, requests=requests, model="claude-haiku-5-5", usage=USAGE)

    def answer(self, answers: Sequence[tuple[ToolRequest, ToolAnswer]]) -> None:
        self._answers = [a for _, a in answers]
        self._llm.documents += [d for a in self._answers for d in a.documents]


def read_evidence(prompt: str, documents: Sequence[RedactedDocument]) -> Script:
    """Quotes the test pages that carry the exact name of the business, without using any tool."""
    yield from ()
    return reading_of(prompt, dict(enumerate(documents, 1)))


def reading_of(prompt: str, documents: dict[int, RedactedDocument]) -> EvidenceReading:
    names = [prompt.split("\n")[0].removeprefix("The business to check: ")]
    names += [n for line in prompt.split("\n") if line.startswith("Also written: ") for n in line[14:].split("; ")]
    same, findings = [], []
    kinds: dict[str, Any] = {
        "install": "solar_services",
        "office": "office",
        "serves": "service_area",
        "completed": "recent_work",
        "closed": "closed_or_barred",
    }
    for number, document in documents.items():
        text = f"{document.title}\n{document.text}"
        if name := next((n for n in names if n in text), None):
            same.append(SameBusiness(source=number, name_on_page=name))
            findings += [
                Finding(source=number, kind=kind, excerpt=line)
                for line in document.text.split("\n")
                for word, kind in kinds.items()
                if word in line
            ]
    return EvidenceReading(same_business=same, findings=findings)


def read_page_text(documents: Sequence[RedactedDocument]) -> PageReading:
    """Reads test pages, where a line "NAME: x" starts a business and its next lines describe it."""
    businesses: list[BusinessOnPage] = []
    for document in documents:
        for line in document.text.split("\n"):
            if line.startswith("NAME: "):
                name = line.removeprefix("NAME: ")
                businesses.append(
                    BusinessOnPage(
                        name=name,
                        owns_this_site=name in document.text.split("\n")[0],
                        business_type="installation_agency",
                        services=["rooftop_installation"],
                        services_excerpt=None,
                        places=[],
                    )
                )
            elif businesses and "solar" in line.lower():
                businesses[-1].services_excerpt = line
            elif businesses and ("office" in line or "serves" in line):
                relation: Any = "has_office" if "office" in line else "serves"
                place = "Hanamkonda" if "Hanamkonda" in line else "Warangal"
                businesses[-1].places.append(PlaceOnPage(place=place, relation=relation, excerpt=line))
    return PageReading(businesses=businesses)


ORBIT = "NAME: Orbit Solar\nWe fit rooftop solar plants\nOur office: H.No 1-2-3, Main Road, Hanamkonda - 506001"
PAGES: dict[str, str] = {
    "https://orbitsolar.example/": f"Orbit Solar\n{ORBIT}\nCall 9000000001 or mail info@orbitsolar.example",
    "https://list.example/solar": (
        "Solar shops in Warangal\nNAME: Orbit Solar\nsolar panel dealer\nserves Warangal customers\n"
        "NAME: Kazipet Sun Works\nsolar water heaters\nserves Warangal customers"
    ),
    "https://faraway.example/": "Faraway Solar\nNAME: Faraway Solar\nsolar plants\noffice in Karimnagar",
    "https://broken.example/": "",
}


def register_list(_: bytes) -> RegisterList:
    """Two suppliers. The first has the same address as Orbit Solar's website."""
    address = address_key("1-2-3, Main Road - 506001")
    rows = [
        RegisterRow("Orbit Solar Energies", "TSRE990001", "Hanamkonda", "Hanamkonda", "506001", address),
        RegisterRow("Zenith Pumps", "TSRE990002", "Warangal", "Warangal", "506002", None),
    ]
    return RegisterList(rows, 484, None, date(2026, 1, 1), "document_year")


class FakeSearch:
    """Every query finds the same pages."""

    name = "tavily"

    def __init__(self, pages: dict[str, str] | None = None, error: Exception | None = None) -> None:
        self.pages = PAGES if pages is None else pages
        self.error = error
        self.queries: list[str] = []

    async def search(self, query: str) -> SearchResults:
        self.queries.append(query)
        if self.error:
            raise self.error
        hits = [
            redact_document(url=u, title=t.split("\n")[0], text="Solar work in Warangal") for u, t in self.pages.items()
        ]
        return SearchResults(hits=hits, credits=1)


class FakeWeb:
    """Serves the test pages. An empty page is a server error."""

    def __init__(self, pages: dict[str, str] | None = None) -> None:
        self.pages = PAGES if pages is None else pages
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append(url)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        if url.endswith(".pdf"):
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"register")
        text = self.pages.get(url)
        if text is None:
            return httpx.Response(404)
        if not text:
            return httpx.Response(500)
        title, *lines = text.split("\n")
        padding = "".join(f"<p>Read more about our work, part {n}.</p>" for n in range(9))
        body = f"<title>{title}</title>{''.join(f'<p>{x}</p>' for x in lines)}{padding}"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=body)

    def fetcher(self) -> Fetcher:
        return Fetcher(httpx.AsyncClient(transport=httpx.MockTransport(self)), pause=0)


def dependencies(llm: FakeLLM, search: FakeSearch | None = None, web: FakeWeb | None = None) -> Dependencies:
    return Dependencies(llm=llm, search=search or FakeSearch(), fetcher=(web or FakeWeb()).fetcher())
