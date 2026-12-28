import json
import logging

import pytest

from app.logging_setup import RedactingJsonFormatter
from app.services.redaction import RedactedDocument, redact_document, redact_text, redact_value, safe_url


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Call 9876543210 today", "phone"),
        ("+91 98765 43210", "phone"),
        ("+91-98765-43210", "phone"),
        ("(+91) 9876543210", "phone"),
        ("98 76 54 32 10", "phone"),
        ("987-654-3210", "phone"),
        ("0870-2441234", "phone"),
        ("(040) 2345 6789", "phone"),
        ("+91 870 244 1234", "phone"),
        ("Toll free 1800 123 4567", "phone"),
        ("write to info@firm.co.in", "email"),
        ("sales [at] firm [dot] com", "email"),
        ("sales(at)firm.com", "email"),
        ("pay firm.solar@okaxis", "payment_id"),
        ("chat https://wa.me/919876543210", "contact_link"),
        ("tel:+919876543210", "contact_link"),
        ("GSTIN 36ABCDE1234F1Z5", "gstin"),
        ("PAN ABCDE1234F", "pan"),
        ("Aadhaar 2345 6789 0123", "aadhaar"),
        ("Contact person: Mr. Ravi Kumar", "person_name"),
        ("Proprietor - Lakshmi Devi", "person_name"),
    ],
)
def test_contact_details_are_removed(text: str, kind: str) -> None:
    cleaned, counts = redact_text(text)
    assert counts.get(kind), f"{cleaned!r} {counts}"
    assert not any(ch.isdigit() for ch in cleaned)
    assert "@" not in cleaned
    assert "Ravi" not in cleaned and "Lakshmi" not in cleaned


@pytest.mark.parametrize(
    "text",
    [
        "TSRE180001",
        "Registration TGRE250426 valid for 2024-25",
        "Lashkar Bazar, Hanumakonda, Warangal - 506 001",
        "H. No. 7-1-619/A/10, Flat No. 301",
        "CIN U40106TG2015PTC099999",
        "Installed 1,250 kW across 340 homes since 2016",
        "Subsidy of Rs. 78,000 for 3 kW on 29-12-2026",
        "Director of operations oversees 12 projects",
    ],
)
def test_business_facts_survive(text: str) -> None:
    assert redact_text(text) == (text, {})


@pytest.mark.parametrize("unseen", ["\x00", "\x07", "\ud800", "\u200b", "\ufeff"])
def test_unseen_characters_are_dropped_and_hide_nothing(unseen: str) -> None:
    assert redact_text(f"Solar{unseen} plant")[0] == "Solar plant"
    assert redact_text(f"Call 98765{unseen}43210")[0] == "Call [phone removed]"


def test_layout_and_telugu_joiners_stay() -> None:
    text = "Line one\n\tLine two\nసోలార్\u200c పవర్"
    assert redact_text(text)[0] == text


def test_nested_values_are_redacted() -> None:
    value = {"a": ["x@y.com", {"b": "9876543210"}], "n": 9}
    assert redact_value(value) == {"a": ["[email removed]", {"b": "[phone removed]"}], "n": 9}


def test_url_cleaning() -> None:
    assert safe_url("https://Firm.in/about?utm=1#team") == "https://firm.in/about"
    assert safe_url("https://user:pw@firm.in/") == "https://firm.in/"
    for unsafe in ("https://wa.me/919876543210", "https://x.in/9876543210", "tel:123", "https://[bad", "ftp://x.in"):
        assert safe_url(unsafe) is None


def test_document_can_only_come_from_the_redactor() -> None:
    document = redact_document(url="https://firm.in/", title="Firm", text="Call 9876543210")
    assert document.text == "Call [phone removed]"
    assert document.redactions == {"phone": 1}
    with pytest.raises(TypeError):
        RedactedDocument(url="https://firm.in/", title="Firm", text="Call 9876543210")


def test_log_lines_and_tracebacks_are_redacted() -> None:
    try:
        raise ValueError("failed for owner@firm.in")
    except ValueError as exc:
        record = logging.LogRecord("t", logging.ERROR, "f", 1, "phone %s", ("9876543210",), (ValueError, exc, None))
    line = json.loads(RedactingJsonFormatter().format(record))
    assert line["message"] == "phone [phone removed]"
    assert "owner@" not in line["error"]
