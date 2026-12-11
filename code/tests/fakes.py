"""Scripted LLM client for tests (no network)."""
from __future__ import annotations

from pydantic import BaseModel

from buyorwait.llm import ChatResult, ChatTurn, StructuredResult, ToolSpec


class FakeLLMClient:
    """Replays scripted results in order; an Exception in the script is raised instead."""

    def __init__(self, chats: list | None = None, structured: list | None = None) -> None:
        self.chats = list(chats or [])
        self.structured = list(structured or [])
        self.chat_calls: list[list[ChatTurn]] = []
        self.structured_calls = 0

    @staticmethod
    def _next(script: list):
        item = script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def chat_with_tools(self, model: str, system: str, turns: list[ChatTurn],
                        tools: list[ToolSpec]) -> ChatResult:
        self.chat_calls.append(list(turns))
        return self._next(self.chats)

    def extract_structured(self, model: str, prompt: str, image_png: bytes | None,
                           schema: type[BaseModel]) -> StructuredResult:
        self.structured_calls += 1
        return self._next(self.structured)
