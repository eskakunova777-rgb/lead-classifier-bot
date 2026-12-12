"""Настройки из .env. Всё, что бот знает о внешнем мире, приходит отсюда."""
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

PROVIDERS = ("auto", "openai", "claude_cli", "codex_cli")


@dataclass(frozen=True)
class Settings:
    telegram_token: str
    ai_provider: str
    openai_api_key: str
    openai_base_url: str
    openai_model: str
    claude_model: str
    codex_model: str
    db_path: Path
    json_retries: int
    ai_timeout: float

    def resolved_provider(self) -> str:
        """auto: ключ есть, значит API; ключа нет, значит установленный CLI."""
        if self.ai_provider != "auto":
            return self.ai_provider
        if self.openai_api_key:
            return "openai"
        if shutil.which("claude"):
            return "claude_cli"
        if shutil.which("codex"):
            return "codex_cli"
        return "none"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def load_settings(env_file: Path | None = None) -> Settings:
    load_dotenv(env_file or BASE_DIR / ".env")
    provider = os.getenv("AI_PROVIDER", "auto").strip().lower() or "auto"
    if provider not in PROVIDERS:
        raise ValueError(f"AI_PROVIDER={provider} не поддерживается. Варианты: {', '.join(PROVIDERS)}.")
    db_path = Path(os.getenv("DB_PATH", "leads.db"))
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path
    return Settings(
        telegram_token=os.getenv("TELEGRAM_TOKEN", "").strip(),
        ai_provider=provider,
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "openai/gpt-4o-mini").strip(),
        claude_model=os.getenv("CLAUDE_MODEL", "haiku").strip(),
        codex_model=os.getenv("CODEX_MODEL", "").strip(),
        db_path=db_path,
        json_retries=max(0, _int("JSON_RETRIES", 2)),
        ai_timeout=float(_int("AI_TIMEOUT", 90)),
    )
