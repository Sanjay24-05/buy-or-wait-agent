"""Provider-neutral LLM interface with disk cache, throttle, retries and usage ledger."""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

from pydantic import BaseModel, Field

from . import config


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]


class ToolCall(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class ChatTurn(BaseModel):
    role: Literal["user", "model", "tool"]
    text: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)  # {"name", "response"}
    raw_parts: list[dict[str, Any]] = Field(default_factory=list)     # provider replay data


class ChatResult(BaseModel):
    text: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    raw_parts: list[dict[str, Any]] = Field(default_factory=list)


class StructuredResult(BaseModel):
    data: dict[str, Any]
    input_tokens: int = 0
    output_tokens: int = 0


class UsageRecord(BaseModel):
    model: str
    purpose: str
    input_tokens: int
    output_tokens: int
    live: bool


class TransientError(RuntimeError):
    """Rate limit or temporary unavailability (HTTP 429/503); safe to retry."""


class MissingKeyError(RuntimeError):
    pass


MISSING_KEY_MSG = ("GEMINI_API_KEY not set and the needed result is not cached: "
                   "copy .env.example to .env at the repo root and add your key")


class LLMClient(Protocol):
    def chat_with_tools(self, model: str, system: str, turns: list[ChatTurn],
                        tools: list[ToolSpec]) -> ChatResult: ...

    def extract_structured(self, model: str, prompt: str, image_png: bytes | None,
                           schema: type[BaseModel]) -> StructuredResult: ...


def cache_key(key_parts: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(key_parts, sort_keys=True, default=str).encode()).hexdigest()


class CachedLLM:
    """Cache-first wrapper: hits are free and offline; misses are throttled and retried."""

    def __init__(self, client_factory: Callable[[], LLMClient], cache_dir: Path = config.CACHE_DIR,
                 offline: bool = False, sleep: Callable[[float], None] = time.sleep) -> None:
        self.client_factory = client_factory
        self.cache_dir = cache_dir
        self.offline = offline
        self.ledger: list[UsageRecord] = []
        self._client: LLMClient | None = None
        self._sleep = sleep
        self._last_call = 0.0
        self._rng = random.Random(0)

    def _client_or_raise(self) -> LLMClient:
        if self.offline:
            raise MissingKeyError(MISSING_KEY_MSG)
        if self._client is None:
            self._client = self.client_factory()
        return self._client

    def _throttle(self) -> None:
        wait = config.MIN_SECONDS_BETWEEN_CALLS - (time.monotonic() - self._last_call)
        if wait > 0 and self._last_call:
            self._sleep(wait)
        self._last_call = time.monotonic()

    def _with_retries(self, fn: Callable[[], Any]) -> Any:
        for attempt in range(config.MAX_ATTEMPTS):
            self._throttle()
            try:
                return fn()
            except TransientError:
                if attempt == config.MAX_ATTEMPTS - 1:
                    raise
                self._sleep(2 ** attempt + self._rng.random())
        raise AssertionError("unreachable")

    def _cached(self, key_parts: dict[str, Any], purpose: str, model: str,
                call: Callable[[LLMClient], BaseModel], result_type: type[BaseModel]) -> Any:
        parts = {**key_parts, "model": model, "purpose": purpose, "prompt_version": config.PROMPT_VERSION}
        path = self.cache_dir / f"{cache_key(parts)}.json"
        if path.exists():
            entry = json.loads(path.read_text(encoding="utf-8"))
            result = result_type.model_validate(entry["result"])
            live = False
        else:
            client = self._client_or_raise()
            result = self._with_retries(lambda: call(client))
            self._write(path, {"key_parts": parts, "result": result.model_dump(mode="json")})
            live = True
        self.ledger.append(UsageRecord(model=model, purpose=purpose, live=live,
                                       input_tokens=result.input_tokens,
                                       output_tokens=result.output_tokens))
        return result

    def _write(self, path: Path, entry: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, sort_keys=True, indent=1, default=str), encoding="utf-8")
        os.replace(tmp, path)

    def chat(self, key_parts: dict[str, Any], purpose: str, *, model: str, system: str,
             turns: list[ChatTurn], tools: list[ToolSpec]) -> ChatResult:
        return self._cached(key_parts, purpose, model,
                            lambda c: c.chat_with_tools(model, system, turns, tools), ChatResult)

    def structured(self, key_parts: dict[str, Any], purpose: str, *, model: str, prompt: str,
                   image_png: bytes | None, schema: type[BaseModel]) -> StructuredResult:
        return self._cached(key_parts, purpose, model,
                            lambda c: c.extract_structured(model, prompt, image_png, schema),
                            StructuredResult)
