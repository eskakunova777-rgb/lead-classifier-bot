"""Классификация: промпт, разбор JSON-ответа модели, проверка и повтор при битом JSON.

Здесь нет ни Telegram, ни SQLite: на вход текст и ИИ-клиент, на выход Classification.
"""
import json
import re
from dataclasses import dataclass

CATEGORIES = {
    "service_request": "Заявка на услугу",
    "price_question": "Вопрос о цене",
    "partnership": "Сотрудничество",
    "spam": "Спам",
    "support": "Жалоба или поддержка",
    "other": "Другое",
}

URGENCY = {
    "high": "Высокая",
    "medium": "Средняя",
    "low": "Низкая",
}

URGENCY_ICON = {"high": "🔴", "medium": "🟡", "low": "🟢"}

# Модели иногда отвечают русскими названиями вместо кодов: принимаем и их.
_ALIASES = {
    **{v.lower(): k for k, v in CATEGORIES.items()},
    **{v.lower(): k for k, v in URGENCY.items()},
    "заявка": "service_request", "цена": "price_question", "жалоба": "support",
    "поддержка": "support", "complaint": "support", "pricing": "price_question",
}

MAX_INPUT = 4000

SYSTEM_PROMPT = f"""Ты помощник специалиста по автоматизации и ИИ для экспертов и малого бизнеса.
Тебе присылают входящее сообщение от клиента или незнакомца. Классифицируй его.

Ответь СТРОГО одним JSON-объектом без пояснений и без markdown, ровно с такими полями:
{{"category": "...", "urgency": "...", "summary": "...", "next_step": "..."}}

category, одно из: {", ".join(f"{k} ({v})" for k, v in CATEGORIES.items())}.
urgency, одно из: high (горит срок, клиент теряет деньги или злится), medium (нужен ответ сегодня-завтра), low (может подождать).
summary: выжимка сути на русском, одно предложение, до 160 символов.
next_step: конкретный следующий шаг для специалиста на русском, одно предложение, до 160 символов.

Правила: реклама, массовые рассылки, «раскрутка», крипто-схемы и просьбы перейти по подозрительной ссылке это spam.
Вопрос «сколько стоит» без описания задачи это price_question, а описание задачи с бюджетом это service_request.
Не выдумывай факты, которых нет в сообщении."""


class ParseError(ValueError):
    """Ответ модели не удалось превратить в проверенный JSON."""


@dataclass(frozen=True)
class Classification:
    category: str
    urgency: str
    summary: str
    next_step: str

    @property
    def category_label(self) -> str:
        return CATEGORIES[self.category]

    @property
    def urgency_label(self) -> str:
        return URGENCY[self.urgency]


def _extract_json(text: str) -> dict:
    """Достаёт объект из ответа: чистый JSON, JSON в ```-блоке или JSON среди текста."""
    if not text or not text.strip():
        raise ParseError("пустой ответ")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start == -1 or end <= start:
            raise ParseError("в ответе нет JSON-объекта") from None
        try:
            data = json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError as e:
            raise ParseError(f"битый JSON: {e.msg}") from None
    if not isinstance(data, dict):
        raise ParseError("ожидался JSON-объект, пришло другое")
    return data


def _code(value, allowed: dict, field: str) -> str:
    raw = str(value or "").strip().lower()
    if raw in allowed:
        return raw
    if raw in _ALIASES and _ALIASES[raw] in allowed:
        return _ALIASES[raw]
    raise ParseError(f"поле {field}: недопустимое значение «{value}»")


def _short(value, field: str, limit: int = 300) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ParseError(f"поле {field} пустое")
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def parse_response(text: str) -> Classification:
    data = _extract_json(text)
    missing = [f for f in ("category", "urgency", "summary", "next_step") if f not in data]
    if missing:
        raise ParseError(f"нет полей: {', '.join(missing)}")
    return Classification(
        category=_code(data["category"], CATEGORIES, "category"),
        urgency=_code(data["urgency"], URGENCY, "urgency"),
        summary=_short(data["summary"], "summary"),
        next_step=_short(data["next_step"], "next_step"),
    )


def classify(client, message: str, retries: int = 2) -> Classification:
    """Спрашивает модель; при битом JSON повторяет с объяснением ошибки, всего 1 + retries попыток.

    Ошибки самого клиента (ключ, сеть, лимит) не ловим: их покажет обработчик.
    """
    message = message.strip()
    if not message:
        raise ParseError("пустое сообщение")
    user = f"Входящее сообщение:\n<<<\n{message[:MAX_INPUT]}\n>>>"
    prompt, last_error = user, None
    for _ in range(retries + 1):
        answer = client.complete(SYSTEM_PROMPT, prompt)
        try:
            return parse_response(answer)
        except ParseError as e:
            last_error = e
            prompt = (f"{user}\n\nТвой прошлый ответ не прошёл проверку ({e}):\n{answer[:1000]}\n\n"
                      "Ответь заново только одним JSON-объектом с полями category, urgency, summary, next_step.")
    raise ParseError(f"модель {retries + 1} раза ответила не по формату: {last_error}")


def format_result(c: Classification) -> str:
    """Текст ответа бота (HTML-разметка Telegram)."""
    from html import escape
    return (f"<b>Категория:</b> {c.category_label}\n"
            f"<b>Срочность:</b> {URGENCY_ICON[c.urgency]} {c.urgency_label}\n"
            f"<b>Суть:</b> {escape(c.summary)}\n"
            f"<b>Следующий шаг:</b> {escape(c.next_step)}")
