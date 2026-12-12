"""Слой Telegram без сети: подменяем сессию aiogram и смотрим, что бот отправил бы."""
import asyncio
from datetime import datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendChatAction, SendDocument, SendMessage
from aiogram.types import Chat, Message, Update, User

from db import Repository
from handlers import create_router

GOOD = '{"category": "price_question", "urgency": "low", "summary": "Спрашивают цену бота", "next_step": "Уточнить задачу"}'
CHAT = Chat(id=42, type="private")
USER = User(id=42, is_bot=False, first_name="Тест")


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def make_request(self, bot, method, timeout=None):
        self.sent.append(method)
        if isinstance(method, (SendMessage, SendDocument)):
            return Message(message_id=len(self.sent), date=datetime.now(), chat=CHAT)
        if isinstance(method, SendChatAction):
            return True
        raise AssertionError(f"неожиданный вызов {type(method).__name__}")

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""


class FakeClient:
    label = "поддельный ИИ"

    def complete(self, system, user):
        return GOOD


def send(dp, bot, text, n=[0]):
    n[0] += 1
    update = Update(update_id=n[0], message=Message(
        message_id=n[0], date=datetime.now(), chat=CHAT, from_user=USER, text=text))
    asyncio.run(dp.feed_update(bot, update))


@pytest.fixture
def env(tmp_path):
    def make(client=FakeClient(), error=""):
        repo = Repository(tmp_path / "h.db")
        session = FakeSession()
        bot = Bot("123456:TEST", session=session)
        dp = Dispatcher()
        dp.include_router(create_router(repo, client, error))
        return dp, bot, session, repo
    return make


def texts(session):
    return [m.text for m in session.sent if isinstance(m, SendMessage)]


def test_text_is_classified_and_saved(env):
    dp, bot, session, repo = env()
    send(dp, bot, "Сколько стоит бот?")
    assert "Вопрос о цене" in texts(session)[-1]
    assert repo.stats(42) == {"price_question": 1}


def test_stats_and_last_after_message(env):
    dp, bot, session, repo = env()
    send(dp, bot, "Сколько стоит бот?")
    send(dp, bot, "/stats")
    assert "Всего разобрано:</b> 1" in texts(session)[-1]
    send(dp, bot, "/last 3")
    assert "Спрашивают цену бота" in texts(session)[-1]


def test_export_sends_csv(env):
    dp, bot, session, repo = env()
    send(dp, bot, "Сколько стоит бот?")
    send(dp, bot, "/export")
    assert isinstance(session.sent[-1], SendDocument)


def test_without_ai_bot_explains(env):
    dp, bot, session, repo = env(client=None, error="нет ключа")
    send(dp, bot, "Сколько стоит бот?")
    assert "Разбор недоступен: нет ключа" in texts(session)[-1]
    assert repo.stats(42) == {}


def test_bad_last_argument_and_unknown_command(env):
    dp, bot, session, repo = env()
    send(dp, bot, "/last много")
    assert "Укажите число" in texts(session)[-1]
    send(dp, bot, "/foo")
    assert "Такой команды нет" in texts(session)[-1]
