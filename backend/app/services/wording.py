"""Rules for what a campaign may say. Pure functions, no model.

They catch promises nobody may make, amounts that match no offer, and unfinished text. They work
on patterns, so an unusual wording can slip through. A person still reads every message.
"""

import re
import unicodedata
from collections.abc import Collection, Iterable
from decimal import Decimal, InvalidOperation

from app.graph.contracts import Language
from app.services.budget import rupees
from app.services.campaign_rules import Problem, campaign_rules
from app.services.redaction import redact_text

LINK = "{link}"
LANGUAGE_NAMES: dict[str, str] = {"en": "English", "te": "Telugu"}
MAX_SUBJECT, MAX_BODY = 150, 1500

_WORK = r"(?:projects?|works?|orders?|jobs?|leads?|contracts?)"
_PAY = r"(?:incomes?|earnings?|wages?|pay|profits?|revenue)"
# What the text would promise, and how to recognise it. Telugu letters do not work with \b.
_PROMISES: list[tuple[str, re.Pattern[str]]] = [
    ("a guarantee", re.compile(r"\bguarant\w*|\bassured\b|హామీ|గ్యారం?[టం]ీ|గ్యారెంటీ|గారంటీ", re.I)),
    (
        "an income",
        re.compile(
            rf"\b(?:fixed|regular|steady|stable|monthly|weekly|daily|extra|additional|higher|more|increased?)\s+{_PAY}\b"
            r"|\bearn(?:ing)?\s+(?:more|extra|lakhs?|thousands)\b"
            rf"|\b(?:increase|boost|grow|raise|double)\s+(?:your\s+|their\s+)?{_PAY}\b"
            r"|\b(?:per|every|each)\s+(?:day|week|month|year)\b(?=[^.!?\n]*\bearn)"
            r"|\bearn\b[^.!?\n]{0,40}\b(?:per|a|every|each)\s+(?:day|week|month|year)\b"
            r"|\bsalar(?:y|ies|ied)\b"
            r"|(?:స్థిర|నెలవారీ|నెలసరి|రెగ్యులర్|అదనపు|ఎక్కువ|అధిక|నిరంతర|క్రమమైన|మంచి)\S*\s*(?:ఆదాయ|సంపాదన|వేతన|లాభ)"
            r"|(?:ఆదాయ|సంపాదన|లాభ)\S*\s*(?:పెంచు|పెరుగు|పెరిగ)|జీతం|జీతాలు",
            re.I,
        ),
    ),
    (
        "projects or work",
        re.compile(
            rf"\b(?:regular|steady|constant|continuous|consistent|unlimited|confirmed|secured?|more)\s+"
            rf"(?:(?:flow|supply|stream|pipeline)\s+of\s+)?(?:solar\s+|new\s+)?{_WORK}\b"
            rf"|\b(?:will|shall|you'll|we'll)\s+(?:get|receive|be\s+given|be\s+awarded|have|give\s+you|send\s+you)"
            rf"\s+(?:\w+\s+){{0,3}}{_WORK}\b"
            r"|(?:నిరంతర|రెగ్యులర్|క్రమమైన|స్థిర|ఖచ్చిత|కచ్చిత|మరిన్ని|ఎక్కువ)\S*\s*(?:సోలార్\s*)?"
            r"(?:ప్రాజెక్ట|ఆర్డర|కాంట్రాక్ట|పనులు|పని\s)"
            r"|(?:ప్రాజెక్ట|ఆర్డర|కాంట్రాక్ట|పనులు)\S*\s*(?:ఇస్తా|లభిస్తాయి|వస్తాయి|అందిస్తా|పొందుతా)",
            re.I,
        ),
    ),
    (
        "employment",
        re.compile(
            r"\b(?:permanent|full[- ]time|government|secure)\s+(?:jobs?|employment|positions?)\b"
            r"|\bjob\s+(?:offers?|security)\b|\bwe\s+are\s+hiring\b"
            r"|(?:శాశ్వత|పర్మినెంట్|ప్రభుత్వ)\S*\s*(?:ఉద్యోగ|ఉపాధి)|ఉద్యోగ(?:ం|ాలు)\s*(?:ఇస్తా|లభిస్త|కల్పిస్తా)",
            re.I,
        ),
    ),
    (
        "contractual benefits",
        re.compile(
            r"\b(?:contractual|legal)\s+(?:benefits?|rights?|entitlements?)\b"
            r"|\bexclusive\s+(?:rights?|territor\w+|contracts?|areas?)\b|\bpriority\s+(?:for|in|access\s+to)\s+"
            rf"(?:\w+\s+)?{_WORK}\b|ప్రత్యేక\s*హక్కు",
            re.I,
        ),
    ),
    (
        "official backing",
        re.compile(
            r"\b(?:government|govt\.?|tgredco|mnre|ministry)[- ](?:approved|backed|endorsed|supported)\b"
            r"|ప్రభుత్వ\S*\s*(?:ఆమోద|మద్దతు)",
            re.I,
        ),
    ),
]
_FASTER_PAYMENT = re.compile(
    r"\b(?:fast(?:er)?|quick(?:er)?|early|earlier|instant|same[- ]day|on[- ]time|timely|prompt|immediate)\s+payments?\b"
    r"|(?:వేగవంత|త్వరిత|తక్షణ|సకాలంలో|వేగంగా)\S*\s*(?:చెల్లింపు|పేమెంట్)",
    re.I,
)
# "We do not guarantee projects" is honest. "Not only guaranteed work" is not, and neither is
# "no fees and guaranteed work", where the "no" belongs to something else.
_NEGATION = re.compile(r"\b(?:no|not|never|cannot|without)\b|n['’]t\b", re.I)
_NEW_CLAUSE = re.compile(r"[,;:–—]|\s-\s|\b(?:and|but|yet|while|so|only|just|merely)\b|కానీ", re.I)
# Telugu puts the negation last.
_TELUGU_NEGATION = re.compile(r"లేదు|లేవు|కాదు|కావు|ఇవ్వద|ఇవ్వడం\s*లేద|ఇవ్వము|ఇవ్వం|ఇవ్వలే|ఉండద|ఉండవు")
_SENTENCE = re.compile(r"[.!?।\n]+")

_AMOUNT = re.compile(
    r"(?:₹|\brs\b\.?|\binr\b|రూ\.?)\s*(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:/-|rupees?\b|రూపాయ|రూ(?![\u0c00-\u0c7f]))",
    re.I,
)
_YEAR = re.compile(r"(?<![\d,.])(?:19|20)\d{2}(?![\d,]|\.\d)")
_WEB_ADDRESS = re.compile(r"https?://\S+|\bwww\.\S+|\b[a-z0-9-]+\.(?:com|in|org|net|co|io|link|ly)\b(?:/\S*)?", re.I)
_PLACEHOLDER = re.compile(r"\{(?!link\})[^{}\n]*\}|\[[^\[\]\n]{1,60}\]|<[^<>\n]{1,60}>|\bX{3,}\b")
_TELUGU = re.compile(r"[\u0c00-\u0c7f]")


def tidy(text: str) -> str:
    """Lines without stray spaces, and never more than one empty line."""
    lines = "\n".join(" ".join(line.split()) for line in text.strip().splitlines())
    return re.sub(r"\n{3,}", "\n\n", lines)


def free_link(text: str) -> str:
    """A new line after the link. A full stop right behind a web address can become part of it."""
    return re.sub(r"\{link\}[.,;।]+[ ]*", f"{LINK}\n", text).strip()


def with_note(body: str, language: Language) -> str:
    note = campaign_rules().standard_note[language]
    return body if _has_note(body, language) else f"{body}\n\n{note}"


def check_statements(texts: Iterable[str]) -> list[Problem]:
    """Promises that no part of a campaign may make, in English or Telugu."""
    problems = []
    for text in texts:
        for sentence in _SENTENCE.split(_plain(text)):
            for what, pattern in _patterns():
                for found in pattern.finditer(sentence):
                    if _is_denied(sentence, found):
                        continue
                    words = " ".join(sentence.split())
                    problems.append(Problem("promise", f"This promises {what}: “{_short(words)}”"))
                    break
    return list(dict.fromkeys(problems))


def _is_denied(sentence: str, promise: re.Match[str]) -> bool:
    before, after = sentence[: promise.start()], sentence[promise.end() :]
    if words := list(_NEGATION.finditer(before)):
        return not _NEW_CLAUSE.search(before[words[-1].end() :])
    denied = _TELUGU_NEGATION.search(after)
    return denied is not None and not _NEW_CLAUSE.search(after[: denied.start()])


def check_amounts(text: str, allowed: Collection[Decimal]) -> list[Problem]:
    """Amounts in rupees must be the amount of a cash offer."""
    problems = []
    for found in _AMOUNT.finditer(_plain(text)):
        try:
            amount = Decimal((found[1] or found[2]).replace(",", ""))
        except InvalidOperation:
            continue
        if amount not in allowed:
            shown = found.group().strip()
            if allowed:
                right = " and ".join(rupees(a) for a in sorted(allowed))
                text_ = f"“{shown}” is not an amount this campaign offers in cash. It offers {right}."
            else:
                text_ = f"“{shown}” is stated, but the campaign has no cash offer. Other costs are internal."
            problems.append(Problem("amount_not_offered", text_))
    return list(dict.fromkeys(problems))


def check_years(texts: Iterable[str], given: str) -> list[Problem]:
    """Years in a model's draft that were not in its facts. It does not know today's date, so it made them up."""
    stated = {year for text in texts for year in _YEAR.findall(_AMOUNT.sub(" ", _plain(text)))}
    return [
        Problem("year_made_up", f"It names the year {year}, which is not in the facts. Name no year.")
        for year in sorted(stated - set(_YEAR.findall(given)))
    ]


def check_message(
    language: Language,
    *,
    subject: str | None,
    body: str,
    follow_up: str | None,
    is_invitation: bool,
    allowed: Collection[Decimal],
) -> list[Problem]:
    """Everything that is wrong with one message, its follow-up and its subject."""
    name = LANGUAGE_NAMES[language]
    # What the part is called, its text, how many links it needs, whether it needs the note, and its limit.
    parts = [
        (f"The {name} {'invitation' if is_invitation else 'message'}", body, 0 if is_invitation else 1, True, MAX_BODY)
    ]
    if not is_invitation:
        parts += [
            (f"The {name} subject", subject or "", 0, False, MAX_SUBJECT),
            (f"The {name} follow-up", follow_up or "", 1, False, MAX_BODY),
        ]
    problems = []
    for where, text, links, needs_note, limit in parts:
        if not text.strip():
            problems.append(Problem("text_missing", f"{where} is empty."))
            continue
        own = _without_note(text, language)
        found = [*check_statements([own]), *check_amounts(own, allowed), *_check_form(text)]
        if len(text) > limit:
            found.append(Problem("too_long", f"It is {len(text)} characters long. The limit is {limit}."))
        if not _in_language(own, language):
            found.append(Problem("wrong_language", f"It is not written in {name}."))
        for wrong, right in campaign_rules().misspelt_names.items():
            if _plain(wrong) in _plain(text):
                found.append(Problem("misspelt_name", f"It says “{wrong}”. The right spelling is “{right}”."))
        if links and text.count(LINK) != links:
            found.append(Problem("link_missing", f"It must contain {LINK} once, where the registration link goes."))
        if not links and LINK in text:
            found.append(Problem("link_not_needed", f"{LINK} belongs in the message and the follow-up only."))
        if needs_note and not _has_note(text, language):
            note = campaign_rules().standard_note[language]
            found.append(Problem("note_missing", f"It must contain this sentence: “{note}”"))
        problems += [Problem(p.code, f"{where}: {p.message[0].lower() + p.message[1:]}") for p in found]
    return problems


def _check_form(text: str) -> list[Problem]:
    problems = []
    if redact_text(text)[1]:
        problems.append(Problem("contact_details", "It contains contact details. Partners answer through the link."))
    if found := _WEB_ADDRESS.search(text):
        problems.append(Problem("web_address", f"It contains a web address: “{found.group()}”. Use {LINK}."))
    if found := _PLACEHOLDER.search(text):
        problems.append(Problem("placeholder", f"It contains something to fill in: “{found.group()}”."))
    return problems


def _patterns() -> list[tuple[str, re.Pattern[str]]]:
    if campaign_rules().offers["faster_payment"].enabled:
        return _PROMISES
    return [*_PROMISES, ("faster payment, which Claro has not agreed to", _FASTER_PAYMENT)]


def _plain(text: str) -> str:
    """One way of writing each letter, without the invisible joiners that Telugu text may contain."""
    return re.sub("[\u200c\u200d]", "", unicodedata.normalize("NFC", text))


def _has_note(text: str, language: Language) -> bool:
    note = _plain(campaign_rules().standard_note[language])
    return " ".join(note.split()) in " ".join(_plain(text).split())


def _without_note(text: str, language: Language) -> str:
    note = _plain(campaign_rules().standard_note[language])
    return re.sub(r"\s+".join(re.escape(w) for w in note.split()), " ", _plain(text))


def _in_language(text: str, language: Language) -> bool:
    """Names such as "Claro Energy" stay in Latin letters in Telugu text."""
    letters = [c for c in text.replace(LINK, "") if unicodedata.category(c)[0] == "L"]
    telugu = sum(1 for c in letters if _TELUGU.match(c))
    return telugu == 0 if language == "en" else telugu > len(letters) / 3


def _short(text: str) -> str:
    return text if len(text) <= 120 else f"{text[:117].rstrip()}..."
