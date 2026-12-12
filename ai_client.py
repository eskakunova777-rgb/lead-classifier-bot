"""Слой ИИ: один метод complete(system, user) -> str у трёх провайдеров.

openai      OpenAI-совместимый API (OpenAI, OpenRouter, ProxyAPI): адрес и ключ из .env.
claude_cli  установленный Claude Code (`claude -p`), вход по подписке, без ключа.
codex_cli   установленный Codex (`codex exec`), вход по подписке, без ключа.

CLI-провайдеры нужны для локальной демонстрации, когда ключа API нет.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from config import Settings


class AIError(Exception):
    """Понятная пользователю ошибка ИИ-слоя."""


class AIUnavailable(AIError):
    """Провайдер не настроен: бот работает, но классифицировать не может."""


class OpenAICompatibleClient:
    def __init__(self, api_key: str, base_url: str, model: str, timeout: float):
        if not api_key:
            raise AIUnavailable("Нет OPENAI_API_KEY в .env. Впишите ключ или выберите AI_PROVIDER=claude_cli.")
        from openai import OpenAI
        self._client = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=1)
        self.model = model
        self.label = f"API {base_url.split('//')[-1].split('/')[0]}, модель {model}"
        self._json_mode = True

    def complete(self, system: str, user: str) -> str:
        import openai
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        try:
            try:
                kwargs = {"response_format": {"type": "json_object"}} if self._json_mode else {}
                resp = self._client.chat.completions.create(
                    model=self.model, messages=messages, temperature=0, **kwargs)
            except openai.BadRequestError:
                if not self._json_mode:
                    raise
                # Не все модели у посредников знают response_format: повторяем без него.
                self._json_mode = False
                resp = self._client.chat.completions.create(
                    model=self.model, messages=messages, temperature=0)
        except openai.AuthenticationError:
            raise AIError("Ключ API не принят (401). Проверьте OPENAI_API_KEY и OPENAI_BASE_URL.") from None
        except openai.PermissionDeniedError:
            raise AIError("Доступ запрещён (403): ключ не подходит к этой модели или адресу.") from None
        except openai.RateLimitError:
            raise AIError("Лимит запросов или баланс исчерпан (429). Попробуйте позже.") from None
        except openai.NotFoundError:
            raise AIError(f"Модель {self.model} не найдена у провайдера. Проверьте OPENAI_MODEL.") from None
        except openai.APITimeoutError:
            raise AIError("ИИ не ответил вовремя. Попробуйте ещё раз.") from None
        except openai.APIConnectionError:
            raise AIError("Нет связи с сервером ИИ. Проверьте интернет и OPENAI_BASE_URL.") from None
        except openai.APIStatusError as e:
            raise AIError(f"Сервер ИИ вернул ошибку {e.status_code}.") from None
        text = (resp.choices[0].message.content or "").strip() if resp.choices else ""
        if not text:
            raise AIError("Пустой ответ модели.")
        return text


def _clean_env() -> dict:
    """CLI получает только базовые переменные: ключи и токены из .env ему не нужны."""
    keep = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR")
    return {k: os.environ[k] for k in keep if k in os.environ}


def _run(command: list[str], prompt: str, timeout: float, cwd: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, input=prompt, capture_output=True, text=True,
                              timeout=timeout, cwd=cwd, env=_clean_env())
    except subprocess.TimeoutExpired:
        raise AIError(f"{command[0]} не ответил за {timeout:g} с.") from None


class ClaudeCliClient:
    def __init__(self, model: str, timeout: float):
        if not shutil.which("claude"):
            raise AIUnavailable("Программа claude не найдена. Установите Claude Code или впишите ключ API.")
        self.model, self.timeout = model, timeout
        self.label = f"Claude Code CLI (подписка), модель {model}"

    def complete(self, system: str, user: str) -> str:
        command = ["claude", "-p", "--model", self.model, "--system-prompt", system,
                   "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                   "--disable-slash-commands", "--no-session-persistence",
                   "--output-format", "text"]
        with tempfile.TemporaryDirectory(prefix="lead_bot_") as folder:
            done = _run(command, user, self.timeout, folder)
        out = done.stdout.strip()
        if done.returncode != 0 or not out:
            detail = " ".join((done.stderr or out or "нет описания").split())[:200]
            raise AIError(f"Claude Code: ошибка. {detail}")
        return out


class CodexCliClient:
    def __init__(self, model: str, timeout: float):
        if not shutil.which("codex"):
            raise AIUnavailable("Программа codex не найдена. Установите Codex или впишите ключ API.")
        self.model, self.timeout = model, timeout
        self.label = f"Codex CLI (подписка){', модель ' + model if model else ''}"

    def complete(self, system: str, user: str) -> str:
        with tempfile.TemporaryDirectory(prefix="lead_bot_") as folder:
            answer = Path(folder) / "answer.txt"
            command = ["codex", "exec", "--ephemeral", "--skip-git-repo-check",
                       "--sandbox", "read-only", "--output-last-message", str(answer)]
            if self.model:
                command += ["-m", self.model]
            done = _run(command + ["-"], f"ИНСТРУКЦИЯ:\n{system}\n\nСООБЩЕНИЕ:\n{user}", self.timeout, folder)
            out = answer.read_text(encoding="utf-8").strip() if answer.exists() else ""
        if not out:
            detail = " ".join((done.stderr or "нет описания").split())[-200:]
            raise AIError(f"Codex: ошибка. {detail}")
        return out


def build_client(settings: Settings):
    """Собирает клиента по настройкам или бросает AIUnavailable с понятной причиной."""
    provider = settings.resolved_provider()
    if provider == "openai":
        return OpenAICompatibleClient(settings.openai_api_key, settings.openai_base_url,
                                      settings.openai_model, settings.ai_timeout)
    if provider == "claude_cli":
        return ClaudeCliClient(settings.claude_model, settings.ai_timeout)
    if provider == "codex_cli":
        return CodexCliClient(settings.codex_model, settings.ai_timeout)
    raise AIUnavailable("ИИ не настроен: нет OPENAI_API_KEY в .env и не найдены claude или codex.")
