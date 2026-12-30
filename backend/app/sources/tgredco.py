"""Reads TGREDCO's lists of empanelled suppliers.

The columns with contact names, phone numbers and email addresses are dropped here
by position. They never leave this module, and neither does the street address: only
the town, PIN code and a keyed hash of the address are returned. Of suppliers outside
the area only the name, number and hash are kept, to check firms that say they serve it.
"""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date

import pdfplumber

from app.services.entity_resolution import address_key, pin_code
from app.services.geography import geography
from app.services.redaction import clean

ISSUER = "tgredco"
REGISTRATION = re.compile(r"\bTS[A-Z]{2}\s?\d{6}\b")
_CONTACT_PERSON = re.compile(r"(?is)\bcont(?:act)?\.?\s*person\b.*")
_ADDRESS_START = re.compile(
    r"(?i)^\s*(?:#|\d|h\.?\s?no|d\.?\s?no|door|plot|flat|shop|ground|sy\.?\s?no|survey|suite|office|"
    r"(?:1st|first|2nd|second|3rd|third)\b|p\.?\s?no|near|opp|beside|behind|c/o|vill)"
)
# "Adarsha Solar 9-4-364, Road No 9" and "Rama Energies H.No. 5-7-167": address on the same line.
_INLINE_ADDRESS = re.compile(
    r"(?i)\s+(?:#|h\.?\s?no\b|d\.?\s?no\b|door no|plot\b|flat no|shop no|ground\s+floor|\d{1,3}-\s?[\d/]).*"
)
# "AR Solar Solutions H" and "No. 2-7, ...": the line ends inside "H No."
_HOUSE_NUMBER_REST = re.compile(r"(?i)no\.?\s*\d")
_STATED_DATE = re.compile(r"(?i)\bdt[:.\s]*(\d{1,2})[-./](\d{1,2})[-./](\d{4})")
_CATEGORY = re.compile(r"(?i)\blist of empanelled suppliers of ([^\n]*(?:\n[^\n]*power plants[^\n]*)?)")


class UnreadableRegister(Exception):
    pass


@dataclass(frozen=True)
class RegisterRow:
    name: str
    registration: str | None
    town: str
    district: str
    pin: str | None
    address_key: str | None

    @property
    def line(self) -> str:
        """How the row is stored and quoted as evidence."""
        place = self.town if self.town == self.district else f"{self.town}, {self.district}"
        parts = [self.name, f"Regn. No. {self.registration}" if self.registration else "PM Surya Ghar vendor", place]
        return " | ".join([*parts, *([self.pin] if self.pin else [])])


@dataclass(frozen=True)
class OtherSupplier:
    """A supplier with an address outside the area."""

    name: str
    registration: str
    address_key: str | None

    @property
    def line(self) -> str:
        return f"{self.name} | Regn. No. {self.registration}"


@dataclass(frozen=True)
class RegisterList:
    rows: list[RegisterRow]
    total: int
    category: str | None
    published: date | None
    # explicit_date: printed on the list. document_year: worked out from the newest registration.
    date_basis: str
    others: list[OtherSupplier] = field(default_factory=list)


def parse_register(pdf_bytes: bytes) -> RegisterList:
    """Rows in the supported area, and how many suppliers the whole list has."""
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            heading = "\n".join((page.extract_text() or "")[:1500] for page in pdf.pages[:2])
            entries = list(_entries(pdf))
    except Exception as exc:
        raise UnreadableRegister("The register could not be read as a PDF.") from exc
    if not entries:
        raise UnreadableRegister("The register's layout has changed: no supplier rows were found.")
    category = _CATEGORY.search(heading)
    published, basis = _published(heading, [number for number, _ in entries])
    suppliers = [s for number, cell in entries if (s := _supplier(number, cell))]
    return RegisterList(
        rows=[s for s in suppliers if isinstance(s, RegisterRow)],
        others=[s for s in suppliers if isinstance(s, OtherSupplier)],
        total=len(entries),
        category=" ".join(category.group(1).split()) if category else None,
        published=published,
        date_basis=basis,
    )


def _entries(pdf: pdfplumber.PDF) -> Iterator[tuple[str, str]]:
    """(registration cell, supplier cell) for each supplier, joining rows split across pages."""
    pending: tuple[str, str] | None = None
    for page in pdf.pages:
        for table in page.extract_tables():
            for cells in table:
                if len(cells) != 5:
                    continue
                serial, number, supplier = (cell or "" for cell in cells[:3])
                if serial.strip().isdigit() or number.strip():
                    if "Regn" in number:
                        continue
                    if pending:
                        yield pending
                    pending = (number, supplier)
                elif pending and supplier.strip():
                    pending = (pending[0], f"{pending[1]}\n{supplier}")
    if pending:
        yield pending


def _supplier(number_cell: str, supplier_cell: str) -> RegisterRow | OtherSupplier | None:
    supplier = _CONTACT_PERSON.sub("", supplier_cell).strip()
    # "Shop 2, Kakaji Hanam-\nkonda": a word split at the end of a line.
    joined = re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[A-Za-z])", "", supplier)
    name = _supplier_name(supplier)
    address = " ".join(joined.split())
    place = geography().locate(address)
    pin = pin_code(address)
    found = REGISTRATION.search(number_cell)
    registration = found.group().replace(" ", "") if found else None
    if not name:
        return None
    if place is None or (pin and not pin.startswith("506")):
        return OtherSupplier(name, registration, address_key(address)) if registration else None
    return RegisterRow(
        name=name,
        registration=registration,
        town=place.town,
        district=place.district,
        pin=pin,
        address_key=address_key(address),
    )


def _supplier_name(supplier: str) -> str:
    lines = [line.strip() for line in supplier.splitlines() if line.strip()]
    if not lines:
        return ""
    name = lines[0]
    for line in lines[1:3]:
        if name.endswith((",", ".")) or _ADDRESS_START.match(line) or "," in line:
            break
        name = f"{name} {line}"
    name = re.sub(r"(?i)^m/s\.?\s*", "", name)
    name = _INLINE_ADDRESS.sub("", name).split(",")[0]
    if len(lines) > 1 and _HOUSE_NUMBER_REST.match(lines[1]):
        name = re.sub(r"(?i)\s+[hd]\.?$", "", name)
    return clean(name).strip(" .-")


def _published(heading: str, numbers: list[str]) -> tuple[date | None, str]:
    if stated := _STATED_DATE.search(heading):
        day, month, year = (int(g) for g in stated.groups())
        return date(year, month, day), "explicit_date"
    # TSRE260802 was issued in 2026, so a list containing it cannot be older than that.
    years = [int(m.group()[4:].strip()[:2]) for n in numbers if (m := REGISTRATION.search(n))]
    return (date(2000 + max(years), 1, 1), "document_year") if years else (None, "none")
