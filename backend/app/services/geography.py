"""Which places are inside the supported area. Reads config/geography.yaml."""

import re
from dataclasses import dataclass
from functools import lru_cache

import yaml

from app.config import CONFIG_DIR

_FILLER = re.compile(r"\b(?:near|around|in|the|district|city|town|area|region|mandal)\b")


@dataclass(frozen=True)
class Geography:
    state: str
    places: dict[str, str]  # place name -> district
    wider_area: frozenset[str]

    @property
    def districts(self) -> list[str]:
        return list(dict.fromkeys(self.places.values()))

    def district_of(self, place: str) -> str | None:
        return self.places.get(_normalise(place))

    def is_wider_area(self, place: str) -> bool:
        return _normalise(place) in self.wider_area


def _normalise(place: str) -> str:
    letters = re.sub(r"[^a-z ]", " ", place.lower())
    return " ".join(_FILLER.sub(" ", letters).split())


@lru_cache
def geography() -> Geography:
    data = yaml.safe_load((CONFIG_DIR / "geography.yaml").read_text())
    return Geography(
        state=data["state"],
        places={_normalise(p): district for district, entry in data["districts"].items() for p in entry["places"]},
        wider_area=frozenset(_normalise(p) for p in data["wider_area"]),
    )


def coverage_message(places: list[str]) -> str:
    covered = " and ".join(geography().districts)
    return f"This version covers {covered} only. The goal names {', '.join(places)}."
