import pytest

from ai_client import AIUnavailable, OpenAICompatibleClient, build_client
from config import Settings


def settings(**kw):
    base = dict(telegram_token="", ai_provider="openai", openai_api_key="", openai_base_url="https://x/v1",
                openai_model="m", claude_model="haiku", codex_model="", db_path="x.db",
                json_retries=2, ai_timeout=5)
    base.update(kw)
    return Settings(**base)


def test_openai_without_key_is_clear_error():
    with pytest.raises(AIUnavailable, match="OPENAI_API_KEY"):
        build_client(settings())


def test_auto_prefers_api_when_key_present():
    s = settings(ai_provider="auto", openai_api_key="test-key")
    assert s.resolved_provider() == "openai"
    assert isinstance(build_client(s), OpenAICompatibleClient)


def test_auto_without_anything(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    with pytest.raises(AIUnavailable, match="не настроен"):
        build_client(settings(ai_provider="auto"))
