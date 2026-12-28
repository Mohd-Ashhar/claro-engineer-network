"""Claude through the official SDK, always with a schema for the reply."""

from collections.abc import Sequence
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.llm.base import Effort, LLMError, LLMResult, Task, Usage, render_documents
from app.services.redaction import RedactedDocument

# Thinking counts towards this limit, so it is well above the size of any reply.
_MAX_TOKENS = 16_000

_STOPPED = {
    "refusal": ("refused", "The model declined this request.", False),
    "max_tokens": ("cut_off", "The model's reply was cut off.", True),
    "model_context_window_exceeded": ("too_long", "The source text was too long for the model.", False),
    "schema_enforcement_failed": ("invalid_output", "The model's reply did not match the expected format.", True),
}


class AnthropicProvider:
    def __init__(self, settings: Settings, client: anthropic.AsyncAnthropic | None = None) -> None:
        self._settings = settings
        key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else ""
        # The SDK retries rate limits, timeouts and server errors itself.
        self._client = client or (anthropic.AsyncAnthropic(api_key=key, timeout=120, max_retries=3) if key else None)

    def _model(self, task: Task) -> str:
        s = self._settings
        chosen = {"extraction": s.model_extraction, "verification": s.model_verification, "campaign": s.model_campaign}
        return chosen.get(task) or s.model_default

    async def structured[T: BaseModel](
        self,
        *,
        task: Task,
        system: str,
        prompt: str,
        schema: type[T],
        documents: Sequence[RedactedDocument] = (),
        effort: Effort = "low",
    ) -> LLMResult[T]:
        if self._client is None:
            raise LLMError("missing_api_key", "ANTHROPIC_API_KEY is not set. Add it to .env and restart the worker.")
        model = self._model(task)
        content = f"{render_documents(documents)}\n\n{prompt}" if documents else prompt
        try:
            # create() rather than parse(): parse() raises on a cut-off reply and
            # loses the token counts that were still billed.
            reply = await self._client.messages.create(
                model=model,
                max_tokens=_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": content}],
                output_config={
                    "effort": effort,
                    "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)},
                },
            )
        except anthropic.APIError as exc:
            raise _translate(exc, model) from exc

        usage = _usage(reply.usage)
        if reply.stop_reason != "end_turn":
            code, message, retryable = _STOPPED.get(
                str(reply.stop_reason), ("no_output", "The model returned no usable reply.", True)
            )
            raise LLMError(code, message, retryable=retryable, model=reply.model, usage=usage)
        text = next((b.text for b in reversed(reply.content) if b.type == "text"), "")
        try:
            data = schema.model_validate_json(text)
        except ValidationError as exc:
            raise LLMError(
                "invalid_output",
                "The model's reply did not match the expected format.",
                retryable=True,
                model=reply.model,
                usage=usage,
            ) from exc
        return LLMResult(data=data, model=reply.model, usage=usage)


def _usage(usage: Any) -> Usage:
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_input_tokens or 0,
        cache_write_tokens=usage.cache_creation_input_tokens or 0,
    )


def _translate(exc: anthropic.APIError, model: str) -> LLMError:
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return LLMError("invalid_api_key", "Anthropic rejected the API key. Check it in .env.", model=model)
    if isinstance(exc, anthropic.RateLimitError):
        return LLMError("rate_limited", "Anthropic's rate limit was reached. Try again in a few minutes.", model=model)
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMError("unreachable", "Could not reach Anthropic. Check the connection and try again.", model=model)
    if isinstance(exc, anthropic.APIStatusError):
        return LLMError(
            "provider_error", f"Anthropic returned an error (status {exc.status_code}). Try again later.", model=model
        )
    return LLMError("provider_error", "The call to Anthropic failed. Try again later.", model=model)
