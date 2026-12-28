"""Claude through the official SDK, always with a schema for the reply."""

from collections.abc import Sequence
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.llm.base import (
    Effort,
    LLMError,
    LLMResult,
    Task,
    Tool,
    ToolAnswer,
    ToolRequest,
    Turn,
    Usage,
    render_documents,
)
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
        reply = await self._send(
            task=task, system=system, messages=[_opening(prompt, documents)], effort=effort, schema=schema
        )
        return LLMResult(data=_final(reply, schema), model=reply.model, usage=_usage(reply.usage))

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
    ) -> "AnthropicConversation[T]":
        fixed = {
            "task": task,
            "system": system,
            "effort": effort,
            "schema": schema,
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": anthropic.transform_schema(tool.arguments),
                    "strict": True,
                }
                for tool in tools
            ],
            # Every turn sends the whole conversation again, so the earlier part is read from the cache.
            "cache_control": {"type": "ephemeral"},
        }
        return AnthropicConversation(self, schema, {t.name: t for t in tools}, _opening(prompt, documents), fixed)

    async def _send(
        self,
        *,
        task: Task,
        system: str,
        messages: list[dict[str, Any]],
        effort: Effort,
        schema: type[BaseModel],
        **more: Any,
    ) -> Any:
        if self._client is None:
            raise LLMError("missing_api_key", "ANTHROPIC_API_KEY is not set. Add it to .env and restart the worker.")
        model = self._model(task)
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": _MAX_TOKENS,
            "system": system,
            "messages": messages,
            "output_config": {
                "effort": effort,
                "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)},
            },
            **more,
        }
        try:
            # create() rather than parse(): parse() raises on a cut-off reply and
            # loses the token counts that were still billed.
            return await self._client.messages.create(**request)
        except anthropic.APIError as exc:
            raise _translate(exc, model) from exc


class AnthropicConversation[T: BaseModel]:
    """Earlier messages are never changed: the model's thinking is tied to them."""

    def __init__(
        self,
        provider: AnthropicProvider,
        schema: type[T],
        tools: dict[str, Tool],
        opening: dict[str, Any],
        fixed: dict[str, Any],
    ) -> None:
        self._provider, self._schema, self._tools, self._fixed = provider, schema, tools, fixed
        self._messages = [opening]

    async def reply(self, *, tools_allowed: bool) -> Turn[T]:
        choice = {"type": "auto" if tools_allowed else "none"}
        reply = await self._provider._send(**self._fixed, messages=self._messages, tool_choice=choice)
        usage = _usage(reply.usage)
        # Calls in a reply that stopped for any other reason may be incomplete and must not run.
        if reply.stop_reason != "tool_use":
            return Turn(data=_final(reply, self._schema), requests=[], model=reply.model, usage=usage)
        self._messages.append({"role": "assistant", "content": reply.content})
        requests = [self._request(block) for block in reply.content if block.type == "tool_use"]
        return Turn(data=None, requests=requests, model=reply.model, usage=usage)

    def _request(self, block: Any) -> ToolRequest:
        tool, arguments = self._tools.get(block.name), None
        if tool:
            try:
                arguments = tool.arguments.model_validate(block.input)
            except ValidationError:
                pass
        return ToolRequest(id=block.id, name=block.name, arguments=arguments)

    def answer(self, answers: Sequence[tuple[ToolRequest, ToolAnswer]]) -> None:
        results = [
            {
                "type": "tool_result",
                "tool_use_id": request.id,
                "content": _with_documents(answer.text, answer.documents, answer.numbers),
                "is_error": answer.failed,
            }
            for request, answer in answers
        ]
        self._messages.append({"role": "user", "content": results})


def _opening(prompt: str, documents: Sequence[RedactedDocument]) -> dict[str, Any]:
    return {"role": "user", "content": _with_documents(prompt, documents)}


def _with_documents(text: str, documents: Sequence[RedactedDocument], numbers: Sequence[int] = ()) -> str:
    return f"{render_documents(documents, numbers)}\n\n{text}" if documents else text


def _final[T: BaseModel](reply: Any, schema: type[T]) -> T:
    usage = _usage(reply.usage)
    if reply.stop_reason != "end_turn":
        code, message, retryable = _STOPPED.get(
            str(reply.stop_reason), ("no_output", "The model returned no usable reply.", True)
        )
        raise LLMError(code, message, retryable=retryable, model=reply.model, usage=usage)
    text = next((b.text for b in reversed(reply.content) if b.type == "text"), "")
    try:
        return schema.model_validate_json(text)
    except ValidationError as exc:
        raise LLMError(
            "invalid_output",
            "The model's reply did not match the expected format.",
            retryable=True,
            model=reply.model,
            usage=usage,
        ) from exc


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
