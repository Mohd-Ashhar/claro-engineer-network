"""What the workflow needs from a language model, independent of the vendor."""

import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel

from app.services.redaction import RedactedDocument

Effort = Literal["low", "medium", "high"]
Task = Literal["planning", "extraction", "verification", "campaign"]


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass(frozen=True, slots=True)
class LLMResult[T: BaseModel]:
    data: T
    model: str
    usage: Usage


@dataclass(frozen=True, slots=True)
class Tool:
    """Something the model may ask for. The workflow decides whether and how it happens."""

    name: str
    description: str
    arguments: type[BaseModel]


@dataclass(frozen=True, slots=True)
class ToolRequest:
    id: str
    name: str
    # None if the model's input did not fit the tool.
    arguments: BaseModel | None


@dataclass(frozen=True, slots=True)
class ToolAnswer:
    text: str
    documents: Sequence[RedactedDocument] = ()
    # What the documents are called in the conversation.
    numbers: Sequence[int] = ()
    failed: bool = False


@dataclass(frozen=True, slots=True)
class Turn[T: BaseModel]:
    """Either the final reply or requests for tools."""

    data: T | None
    requests: list[ToolRequest]
    model: str
    usage: Usage


# Nothing after these would work either.
FATAL_CODES = {"missing_api_key", "invalid_api_key"}


class LLMError(Exception):
    """A call that produced nothing usable. The message is safe to show to an operator."""

    def __init__(
        self, code: str, message: str, *, retryable: bool = False, model: str | None = None, usage: Usage | None = None
    ) -> None:
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable
        # A failed call can still have been billed.
        self.model, self.usage = model, usage or Usage()


class Conversation[T: BaseModel](Protocol):
    async def reply(self, *, tools_allowed: bool) -> Turn[T]:
        """The model's next turn. Can be called again after an error."""

    def answer(self, answers: Sequence[tuple[ToolRequest, ToolAnswer]]) -> None:
        """Give the results of everything the last turn asked for."""


class LLMProvider(Protocol):
    async def structured[T: BaseModel](
        self,
        *,
        task: Task,
        system: str,
        prompt: str,
        schema: type[T],
        documents: Sequence[RedactedDocument] = (),
        effort: Effort = "low",
    ) -> LLMResult[T]: ...

    def converse[T: BaseModel](
        self,
        *,
        task: Task,
        system: str,
        prompt: str,
        schema: type[T],
        tools: Sequence[Tool],
        documents: Sequence[RedactedDocument] = (),
        effort: Effort = "low",
    ) -> Conversation[T]: ...


@lru_cache
def load_prompt(name: str) -> str:
    return (Path(__file__).parent / "prompts" / f"{name}.md").read_text().strip()


def render_documents(documents: Sequence[RedactedDocument], numbers: Sequence[int] = ()) -> str:
    """Wrap page text so that it cannot be mistaken for instructions.

    The tag carries a random value, so a page cannot close the block itself.
    """
    blocks = []
    for number, document in zip(numbers or range(1, len(documents) + 1), documents, strict=True):
        if not isinstance(document, RedactedDocument):
            raise TypeError("only redacted documents may be sent to a model")
        tag = f"source_{secrets.token_hex(6)}"
        blocks.append(f'<{tag} number="{number}" url="{document.url}">\n{document.title}\n\n{document.text}\n</{tag}>')
    return "\n\n".join(blocks)
