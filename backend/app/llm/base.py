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


class LLMError(Exception):
    """A call that produced nothing usable. The message is safe to show to an operator."""

    def __init__(
        self, code: str, message: str, *, retryable: bool = False, model: str | None = None, usage: Usage | None = None
    ) -> None:
        super().__init__(message)
        self.code, self.message, self.retryable = code, message, retryable
        # A failed call can still have been billed.
        self.model, self.usage = model, usage or Usage()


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


@lru_cache
def load_prompt(name: str) -> str:
    return (Path(__file__).parent / "prompts" / f"{name}.md").read_text().strip()


def render_documents(documents: Sequence[RedactedDocument]) -> str:
    """Wrap page text so that it cannot be mistaken for instructions.

    The tag carries a random value, so a page cannot close the block itself.
    """
    blocks = []
    for number, document in enumerate(documents, 1):
        if not isinstance(document, RedactedDocument):
            raise TypeError("only redacted documents may be sent to a model")
        tag = f"source_{secrets.token_hex(6)}"
        blocks.append(f'<{tag} number="{number}" url="{document.url}">\n{document.title}\n\n{document.text}\n</{tag}>')
    return "\n\n".join(blocks)
