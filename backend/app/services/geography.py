"""Which places are inside the supported area. Reads config/geography.yaml."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property, lru_cache

import yaml

from app.config import CONFIG_DIR

_FILLER = re.compile(r"\b(?:near|around|in|the|district|city|town|area|region|mandal)\b")
# "Warangal Road, Khammam" is an address in Khammam.
_ROAD = r"(?! (?:x |cross )?(?:road|rd|highway|hwy|bypass)\b)"


@dataclass(frozen=True)
class Place:
    town: str
    district: str


@dataclass(frozen=True)
class Geography:
    state: str
    places: dict[str, str]  # place name -> district, including the names of the districts
    district_names: frozenset[str]
    no_longer_in_warangal: tuple[str, ...]
    wider_area: frozenset[str]

    @cached_property
    def districts(self) -> list[str]:
        return list(dict.fromkeys(self.places.values()))

    def district_of(self, place: str) -> str | None:
        return self.places.get(_normalise(place))

    def is_wider_area(self, place: str) -> bool:
        return _normalise(place) in self.wider_area

    @cached_property
    def _mention(self) -> re.Pattern[str]:
        return re.compile(rf"\b(?:{_any_of(self.places)})\b{_ROAD}")

    @cached_property
    def _elsewhere(self) -> re.Pattern[str]:
        return re.compile(rf"\b(?:{_any_of(self.no_longer_in_warangal)})\b{_ROAD}")

    def mentions_area(self, text: str) -> bool:
        return self._mention.search(_plain(text)) is not None

    def named(self, place: str, text: str) -> Place | None:
        """The given place, if it is in the area and the text names it."""
        found = self.locate(place)
        return found if found and f" {_plain(place)} " in f" {_plain(text)} " else None

    def locate(self, text: str) -> Place | None:
        """The most precise place in the area that this address or sentence names."""
        plain = _plain(text)
        found = [m.group() for m in self._mention.finditer(plain)]
        if not found:
            return None
        # A mandal says more than a district name.
        # Hanamkonda was part of Warangal, so an address may name both.
        found.sort(key=lambda name: (name in self.district_names, self.places[name] == "Warangal"))
        name, district = found[0], self.places[found[0]]
        if name not in self.district_names:
            return Place(town=name.title(), district=district)
        if district == "Warangal" and self._elsewhere.search(plain):
            return None
        return Place(town=district, district=district)


def _any_of(names: Iterable[str]) -> str:
    return "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True))


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z]+", " ", text.lower()).split())


def _normalise(place: str) -> str:
    return " ".join(_FILLER.sub(" ", _plain(place)).split())


@lru_cache
def geography() -> Geography:
    data = yaml.safe_load((CONFIG_DIR / "geography.yaml").read_text())
    return Geography(
        state=data["state"],
        places={
            _normalise(p): district
            for district, entry in data["districts"].items()
            for p in entry["spellings"] + entry["places"]
        },
        district_names=frozenset(_normalise(s) for entry in data["districts"].values() for s in entry["spellings"]),
        no_longer_in_warangal=tuple(data["no_longer_in_warangal"]),
        wider_area=frozenset(_normalise(p) for p in data["wider_area"]),
    )


def coverage_message(places: list[str]) -> str:
    covered = " and ".join(geography().districts)
    return f"This version covers {covered} only. The goal names {', '.join(places)}."
