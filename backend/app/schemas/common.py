from typing import Annotated, Literal

from fastapi import Query
from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RequestModel(BaseModel):
    """Request bodies reject fields we did not ask for."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PageMeta(BaseModel):
    page: int
    limit: int
    total: int


class Envelope[T](BaseModel):
    success: Literal[True] = True
    data: T
    meta: PageMeta | None = None


class Page(BaseModel):
    page: Annotated[int, Query(ge=1)] = 1
    limit: Annotated[int, Query(ge=1, le=100)] = 25

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit

    def meta(self, total: int) -> PageMeta:
        return PageMeta(page=self.page, limit=self.limit, total=total)
