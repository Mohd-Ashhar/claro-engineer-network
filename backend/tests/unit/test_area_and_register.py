"""Places in free text, and the official register."""

from datetime import date
from typing import Any

import pytest

from app.services.entity_resolution import address_key
from app.services.geography import Place, geography
from app.sources import tgredco
from app.sources.tgredco import OtherSupplier, RegisterRow, _entries, _published, _supplier, _supplier_name


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("1st Floor, Lashkar Bazar, Hanumakonda, Warangal - 506 001", Place("Hanamkonda", "Hanamkonda")),
        ("Aerpally, Geesugonda Mandal, Warangal, Telangana", Place("Geesugonda", "Warangal")),
        ("Kazipet, Hanamkonda - 506003", Place("Kazipet", "Hanamkonda")),
        ("Deshaipet Road\nWARANGAL", Place("Warangal", "Warangal")),
        ("Hanmakonda Warangal Urban", Place("Hanamkonda", "Hanamkonda")),
        # A road named after the city is not the city.
        ("Warangal X\nRoad, Khammam Rural, Khammam Dist", None),
        ("H.No. 9-3A, Warangal Road, Khammam", None),
        # These left Warangal district years ago.
        ("Jangaon, Warangal Dist", None),
        ("Main Road, Mahabubabad, Warangal", None),
        ("Banjara Hills, Hyderabad", None),
    ],
)
def test_place_in_an_address(address: str, expected: Place | None) -> None:
    assert geography().locate(address) == expected


def test_a_named_place_must_be_in_the_text() -> None:
    area = geography()
    assert area.named("Hanamkonda", "We serve Kazipet and Hanamkonda.") == Place("Hanamkonda", "Hanamkonda")
    assert area.named("Hanamkonda", "We serve Kazipet.") is None
    assert area.named("Karimnagar", "We serve Karimnagar.") is None


@pytest.mark.parametrize(
    ("cell", "name"),
    [
        ("M/s. EXAMPLE BLUE SOLAR\nSYSTEMS\nGround Floor no 2-7-1 Colony", "EXAMPLE BLUE SOLAR SYSTEMS"),
        ("M/s. Example Energies\n55-3-1/3 Some\nNagar", "Example Energies"),
        ("M/s. Example Agencies H.No..\n5-7-1, Bazar", "Example Agencies"),
        ("M/s Example Pvt. Ltd.,\nPlot No. 17", "Example Pvt. Ltd"),
        # The line ends inside "H No.", as in the list of 2026.
        ("M/s. Example Solar Solutions H\nNo. 2-7, Main Office,\nTown", "Example Solar Solutions"),
    ],
)
def test_supplier_name_is_separated_from_the_address(cell: str, name: str) -> None:
    assert _supplier_name(cell) == name


class _Pdf:
    """Pages of tables, in the shape pdfplumber returns."""

    def __init__(self, *pages: list[list[str | None]]) -> None:
        self.pages = [self._Page(rows) for rows in pages]

    class _Page:
        def __init__(self, rows: list[list[str | None]]) -> None:
            self.rows = rows

        def extract_tables(self) -> list[Any]:
            return [self.rows]


def test_rows_split_across_pages_are_joined_and_contact_columns_dropped() -> None:
    header = ["Sl.\nNo", "Regn. No.", "Name & Address of the Supplier", "Tel/Mobile", "E-mail ID"]
    pdf = _Pdf(
        [
            header,
            [
                "1",
                "TSRE990001",
                "M/s. Example Solar\nH.No. 1-2-3, Main Road,",
                "Test Person\n9000000001",
                "a@example.com",
            ],
        ],
        [
            ["", "", "Hanamkonda - 506001", "9000000002", ""],
            ["2", "PM SURYA\nGHAR", "M/s. Other Solar\nKhammam", "", ""],
        ],
    )
    entries = list(_entries(pdf))  # type: ignore[arg-type]
    assert [number for number, _ in entries] == ["TSRE990001", "PM SURYA\nGHAR"]
    assert "9000000001" not in str(entries) and "Test Person" not in str(entries) and "example.com" not in str(entries)

    row = _supplier(*entries[0])
    assert isinstance(row, RegisterRow)
    assert (row.name, row.registration, row.town, row.pin) == ("Example Solar", "TSRE990001", "Hanamkonda", "506001")
    # The stored line has no street address, only a keyed hash that cannot be read back.
    assert row.line == "Example Solar | Regn. No. TSRE990001 | Hanamkonda | 506001"
    assert row.address_key and "1-2-3" not in repr(row)
    assert _supplier(*entries[1]) is None


def test_contact_person_inside_the_address_is_dropped() -> None:
    row = _supplier("TSRE990002", "M/s. Example Solar\nHanamkonda - 506001\nCont. Person: Test Name")
    assert row is not None and "Test Name" not in repr(row)


def test_a_pin_outside_the_area_wins_over_a_place_name() -> None:
    # Kept as a name and number only, to check firms that say they serve the area.
    other = _supplier("TSRE990003", "M/s. Example Solar\n8-3-1, Warangal Colony, Hyderabad - 500 038")
    assert isinstance(other, OtherSupplier)
    assert other.line == "Example Solar | Regn. No. TSRE990003"
    assert other.address_key == address_key("8-3-1, 500038")


def test_list_date_is_printed_or_worked_out_from_the_newest_number() -> None:
    assert _published("Ref: X Dt:15-03-2023", ["TSRE230001"]) == (date(2023, 3, 15), "explicit_date")
    assert _published("No date here", ["TSRE180001", "TSRE260802"]) == (date(2026, 1, 1), "document_year")
    assert _published("No date here", ["PM SURYA GHAR"]) == (None, "none")


def test_an_unreadable_register_is_an_error_not_an_empty_list() -> None:
    with pytest.raises(tgredco.UnreadableRegister):
        tgredco.parse_register(b"%PDF-1.4 not really")


def test_vendor_without_a_number_keeps_a_readable_line() -> None:
    row = RegisterRow("Example Solar", None, "Kazipet", "Hanamkonda", None, None)
    assert row.line == "Example Solar | PM Surya Ghar vendor | Kazipet, Hanamkonda"
