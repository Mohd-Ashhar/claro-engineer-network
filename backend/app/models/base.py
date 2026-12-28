"""Shared column types. The SQL migrations own constraints, triggers and grants."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Numeric, func
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, mapped_column

PrimaryId = Annotated[UUID, mapped_column(primary_key=True, server_default=sql("gen_random_uuid()"))]
CreatedAt = Annotated[datetime, mapped_column(server_default=func.now())]
Money = Annotated[Decimal, mapped_column(Numeric(12, 2), server_default="0")]
Cost = Annotated[Decimal, mapped_column(Numeric(12, 6), server_default="0")]
Score = Annotated[Decimal, mapped_column(Numeric(5, 2))]
Json = dict[str, Any]
JsonList = list[Any]


class Base(DeclarativeBase):
    type_annotation_map = {
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB,
        list[Any]: JSONB,
    }


def fk(target: str, **kwargs: Any) -> Any:
    return mapped_column(ForeignKey(target), **kwargs)
