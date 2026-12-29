"""Google's current Gen AI SDK adapter with manual, bounded function calling."""
import asyncio
import base64
import json
import logging
import re
from typing import Any

from app.llm.base import LLMMessage, LLMProviderError, LLMResponse, LLMToolCall, LLMToolDefinition, LLMUsage

MAX_OUTPUT_TOKENS = 512
logger = logging.getLogger(__name__)


class GeminiProvider:
    def __init__(self, *, api_key: str, model: str, timeout_seconds: int = 60):
        if not api_key:
            raise LLMProviderError("provider_not_configured", "GEMINI_API_KEY is not configured.")
        if not model:
            raise LLMProviderError("provider_not_configured", "GEMINI_MODEL is not configured.")
        from google import genai
        from google.genai import types

        # The SDK defaults to five attempts for gateway errors. Keep transport
        # timeout and retry behavior inside the app's single request budget.
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=max(1, int(timeout_seconds * 0.3)) * 1000,
                retry_options=types.HttpRetryOptions(
                    attempts=3,
                    initial_delay=0.5,
                    max_delay=1.0,
                    exp_base=2.0,
                    jitter=0.1,
                    http_status_codes=[408, 500, 502, 503, 504, 529],
                ),
            ),
        )
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def aclose(self) -> None:
        await asyncio.to_thread(self._client.close)

    @staticmethod
    def _contents(messages: list[LLMMessage], types: Any) -> list[Any]:
        contents = []
        for message in messages:
            parts = []
            if message.content:
                parts.append(types.Part.from_text(text=message.content))
            for call in message.tool_calls:
                thought_signature = (base64.b64decode(call.thought_signature)
                                     if call.thought_signature else None)
                parts.append(types.Part(function_call=types.FunctionCall(
                    id=call.id, name=call.name, args=call.arguments),
                    thought_signature=thought_signature))
            if message.role == "tool":
                try:
                    payload = json.loads(message.content)
                except (TypeError, json.JSONDecodeError):
                    payload = {"text": message.content}
                response_id = message.tool_call_id
                if response_id and response_id.startswith("gemini-call-"):
                    response_id = None
                parts = [types.Part.from_function_response(
                    name=message.tool_name or "unknown", response=payload, id=response_id)]
            contents.append(types.Content(role="model" if message.role == "assistant" else "user", parts=parts))
        return contents

    async def complete(self, *, system: str, messages: list[LLMMessage],
                       tools: list[LLMToolDefinition]) -> LLMResponse:
        from google.genai import errors, types

        declarations = [types.FunctionDeclaration(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=tool.input_schema or {"type": "object", "properties": {}},
        ) for tool in tools]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=declarations)] if declarations else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    self._client.models.generate_content,
                    model=self.model,
                    contents=self._contents(messages, types),
                    config=config,
                ),
                timeout=self.timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            logger.warning("gemini_request_failed category=client_timeout")
            raise LLMProviderError("provider_timeout", "The language model took too long to respond.",
                                   retryable=True) from exc
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            provider_status = getattr(exc, "status", None)
            if not isinstance(provider_status, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", provider_status):
                provider_status = "unknown"
            safe_reason = "unspecified"
            details = getattr(exc, "details", None)
            error_details = details.get("error", {}).get("details", []) if isinstance(details, dict) else []
            if isinstance(error_details, list):
                for item in error_details:
                    reason = item.get("reason") if isinstance(item, dict) else None
                    if isinstance(reason, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", reason):
                        safe_reason = reason
                        break
            logger.warning("gemini_request_failed http_status=%s provider_status=%s reason=%s",
                           code if isinstance(code, int) else "unknown", provider_status, safe_reason)
            if code == 429:
                raise LLMProviderError("provider_quota", "The language model is at its request limit.",
                                       retryable=True) from exc
            if code == 404:
                raise LLMProviderError("model_unavailable", "The configured language model is unavailable.") from exc
            if code in {408, 504}:
                raise LLMProviderError("provider_timeout", "The language model gateway timed out.",
                                       retryable=True) from exc
            if code in {500, 502, 503, 529}:
                raise LLMProviderError("provider_unavailable", "The language model is temporarily unavailable.",
                                       retryable=True) from exc
            raise LLMProviderError("provider_rejected", "The language model rejected the request.") from exc
        except Exception as exc:
            logger.warning("gemini_request_failed category=client_error error_type=%s", type(exc).__name__)
            raise LLMProviderError("provider_unavailable", "The language model is temporarily unavailable.",
                                   retryable=True) from exc

        candidates = getattr(response, "candidates", None) or []
        candidate = candidates[0] if candidates else None
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        text_parts: list[str] = []
        calls: list[LLMToolCall] = []
        for index, part in enumerate(parts):
            text = getattr(part, "text", None)
            if text:
                text_parts.append(text)
            function_call = getattr(part, "function_call", None)
            if function_call:
                args = getattr(function_call, "args", None) or {}
                if not isinstance(args, dict):
                    raise LLMProviderError("malformed_response", "The language model returned invalid tool arguments.")
                thought_signature = getattr(part, "thought_signature", None)
                calls.append(LLMToolCall(
                    id=getattr(function_call, "id", None) or f"gemini-call-{index}",
                    name=getattr(function_call, "name", ""), arguments=args,
                    thought_signature=(base64.b64encode(thought_signature).decode("ascii")
                                       if isinstance(thought_signature, bytes) else None)))
        usage_meta = getattr(response, "usage_metadata", None)
        usage = LLMUsage(
            input_tokens=getattr(usage_meta, "prompt_token_count", None),
            output_tokens=getattr(usage_meta, "candidates_token_count", None),
            total_tokens=getattr(usage_meta, "total_token_count", None),
        )
        text = "\n".join(text_parts).strip() or None
        if not text and not calls:
            raise LLMProviderError("empty_response", "The language model returned an empty response.")
        return LLMResponse(content=text, tool_calls=calls, usage=usage,
                           finish_reason=str(getattr(candidate, "finish_reason", "") or "") or None)
