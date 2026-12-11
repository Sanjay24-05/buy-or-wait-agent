from pathlib import Path

import pytest

from buyorwait import config
from buyorwait.llm import CachedLLM, ChatResult, ChatTurn, MissingKeyError, StructuredResult, TransientError
from tests.fakes import FakeLLMClient

KW = dict(model="m1", system="s", turns=[ChatTurn(role="user", text="hi")], tools=[])


def _llm(tmp_path: Path, fake: FakeLLMClient, **kw) -> tuple[CachedLLM, list[float], list[int]]:
    sleeps: list[float] = []
    built: list[int] = []

    def factory():
        built.append(1)
        return fake
    return CachedLLM(factory, tmp_path, sleep=sleeps.append, **kw), sleeps, built


def test_cache_hit_is_free_and_marked_not_live(tmp_path: Path) -> None:
    fake = FakeLLMClient(chats=[ChatResult(text="a", input_tokens=10, output_tokens=3)])
    llm, _, _ = _llm(tmp_path, fake)
    r1 = llm.chat({"q": 1}, "agent", **KW)
    llm2, _, built = _llm(tmp_path, FakeLLMClient())
    r2 = llm2.chat({"q": 1}, "agent", **KW)
    assert r1 == r2 and built == []
    assert [(u.live, u.input_tokens, u.output_tokens) for u in llm.ledger + llm2.ledger] == [
        (True, 10, 3), (False, 10, 3)]


def test_prompt_version_and_purpose_change_key(tmp_path: Path, monkeypatch) -> None:
    fake = FakeLLMClient(chats=[ChatResult(text=str(i)) for i in range(3)])
    llm, _, _ = _llm(tmp_path, fake)
    llm.chat({"q": 1}, "agent", **KW)
    llm.chat({"q": 1}, "other", **KW)
    monkeypatch.setattr(config, "PROMPT_VERSION", "v2")
    llm.chat({"q": 1}, "agent", **KW)
    assert len(fake.chat_calls) == 3


def test_offline_miss_raises_with_hint(tmp_path: Path) -> None:
    llm, _, built = _llm(tmp_path, FakeLLMClient(), offline=True)
    with pytest.raises(MissingKeyError, match=r"\.env\.example"):
        llm.chat({"q": 9}, "agent", **KW)
    assert built == []


def test_retries_then_success(tmp_path: Path) -> None:
    fake = FakeLLMClient(structured=[TransientError("429"), TransientError("503"),
                                     StructuredResult(data={"x": 1}, input_tokens=5)])
    llm, sleeps, _ = _llm(tmp_path, fake)
    r = llm.structured({"img": 1}, "vision", model="v", prompt="p", image_png=b"", schema=StructuredResult)
    assert r.data == {"x": 1} and fake.structured_calls == 3
    backoffs = [s for s in sleeps if 1.0 <= s < 4.0]  # throttle waits are ~4.5s
    assert len(backoffs) == 2 and 1.0 <= backoffs[0] < 2.0 and 2.0 <= backoffs[1] < 3.0


def test_gives_up_after_max_attempts(tmp_path: Path) -> None:
    fake = FakeLLMClient(structured=[TransientError("429")] * config.MAX_ATTEMPTS)
    llm, _, _ = _llm(tmp_path, fake)
    with pytest.raises(TransientError):
        llm.structured({"img": 2}, "vision", model="v", prompt="p", image_png=None, schema=StructuredResult)
    assert fake.structured_calls == config.MAX_ATTEMPTS
    assert not list(tmp_path.glob("*.json"))


def test_ledger_totals(tmp_path: Path) -> None:
    fake = FakeLLMClient(chats=[ChatResult(input_tokens=i, output_tokens=2 * i) for i in (1, 2, 3)])
    llm, _, _ = _llm(tmp_path, fake)
    for i in range(3):
        llm.chat({"q": i}, "agent", **KW)
    assert sum(u.input_tokens for u in llm.ledger) == 6 and sum(u.output_tokens for u in llm.ledger) == 12


def test_gemini_client_missing_key_message(monkeypatch) -> None:
    from buyorwait.gemini_client import GeminiClient
    monkeypatch.setenv("GEMINI_API_KEY", "")  # load_dotenv never overrides an existing variable
    with pytest.raises(MissingKeyError, match=r"copy \.env\.example to \.env"):
        GeminiClient()
