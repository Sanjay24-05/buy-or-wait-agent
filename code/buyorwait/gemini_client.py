"""Gemini implementation of LLMClient (google-genai SDK).

The key is read from GEMINI_API_KEY, loaded from the repo-root .env by python-dotenv.
"""
from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from . import config
from .llm import (MISSING_KEY_MSG, ChatResult, ChatTurn, MissingKeyError, StructuredResult, ToolCall,
                  ToolSpec, TransientError)

TRANSIENT_CODES = {429, 500, 503, 504}


class GeminiClient:
    def __init__(self) -> None:
        load_dotenv(config.REPO_ROOT / ".env")
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key:
            raise MissingKeyError(MISSING_KEY_MSG)
        self._client = genai.Client(api_key=key)

    def _generate(self, **kw: Any) -> types.GenerateContentResponse:
        try:
            return self._client.models.generate_content(**kw)
        except errors.APIError as e:
            if e.code in TRANSIENT_CODES:
                raise TransientError(f"Gemini {e.code}: {e.status}") from e
            raise

    @staticmethod
    def _contents(turns: list[ChatTurn]) -> list[types.Content]:
        out = []
        for t in turns:
            if t.role == "user":
                out.append(types.Content(role="user", parts=[types.Part(text=t.text or "")]))
            elif t.role == "model":
                parts = [types.Part.model_validate(p) for p in t.raw_parts] or \
                    [types.Part(function_call=types.FunctionCall(name=c.name, args=c.args)) for c in t.tool_calls]
                out.append(types.Content(role="model", parts=parts))
            else:
                out.append(types.Content(role="user", parts=[
                    types.Part.from_function_response(name=r["name"], response=r["response"])
                    for r in t.tool_results]))
        return out

    @staticmethod
    def _usage(resp: types.GenerateContentResponse) -> tuple[int, int]:
        u = resp.usage_metadata
        if u is None:
            return 0, 0
        return (u.prompt_token_count or 0), (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)

    def chat_with_tools(self, model: str, system: str, turns: list[ChatTurn],
                        tools: list[ToolSpec]) -> ChatResult:
        decls = [types.FunctionDeclaration(name=t.name, description=t.description,
                                           parameters_json_schema=t.parameters) for t in tools]
        cfg = types.GenerateContentConfig(
            system_instruction=system, tools=[types.Tool(function_declarations=decls)],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        resp = self._generate(model=model, contents=self._contents(turns), config=cfg)
        cand = resp.candidates[0] if resp.candidates else None
        parts = (cand.content.parts if cand and cand.content else None) or []
        text = "".join(p.text for p in parts if p.text and not p.thought) or None
        calls = [ToolCall(name=p.function_call.name, args=dict(p.function_call.args or {}))
                 for p in parts if p.function_call]
        tin, tout = self._usage(resp)
        return ChatResult(text=text, tool_calls=calls, input_tokens=tin, output_tokens=tout,
                          finish_reason=str(cand.finish_reason) if cand else "NO_CANDIDATE",
                          raw_parts=[p.model_dump(mode="json", exclude_none=True) for p in parts])

    def extract_structured(self, model: str, prompt: str, image_png: bytes | None,
                           schema: type[BaseModel]) -> StructuredResult:
        contents: list[Any] = [prompt]
        if image_png is not None:
            contents.insert(0, types.Part.from_bytes(data=image_png, mime_type="image/png"))
        cfg = types.GenerateContentConfig(response_mime_type="application/json",
                                          response_json_schema=schema.model_json_schema())
        resp = self._generate(model=model, contents=contents, config=cfg)
        tin, tout = self._usage(resp)
        return StructuredResult(data=json.loads(resp.text or "{}"), input_tokens=tin, output_tokens=tout)
