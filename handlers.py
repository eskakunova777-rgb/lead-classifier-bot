"""Слой Telegram: команды и входящие тексты. Логику берёт у classifier и db."""
import asyncio
import logging
from datetime import date
from html import escape

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BotCommand, BufferedInputFile, Message

from ai_client import AIError
from classifier import CATEGORIES, URGENCY_ICON, ParseError, classify, format_result
from db import Repository

log = logging.getLogger(__name__)

COMMANDS = [
    BotCommand(command="help", description="Что умеет бот"),
    BotCommand(command="stats", description="Сводка по категориям"),
    BotCommand(command="last", description="Последние сообщения: /last 5"),
    BotCommand(command="export", description="Выгрузка в CSV"),
]

HELP = (
    "Я разбираю входящие сообщения и заявки.\n\n"
    "Перешлите мне сообщение клиента или вставьте его текст. В ответ пришлю:\n"
    "• категорию (заявка, вопрос о цене, сотрудничество, спам, жалоба, другое);\n"
    "• срочность;\n"
    "• короткую выжимку;\n"
    "• следующий шаг.\n\n"
    "Каждый разбор сохраняется в базу.\n\n"
    "/stats  сводка по категориям\n"
    "/last 5  последние разборы (до 20)\n"
    "/export  все разборы файлом CSV\n"
    "/help  эта справка"
)


def create_router(repo: Repository, client, client_error: str = "", retries: int = 2) -> Router:
    """client может быть None: тогда бот отвечает на команды, а на тексты объясняет, чего не хватает."""
    router = Router()
    provider = getattr(client, "label", "")

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def cmd_help(message: Message):
        await message.answer(HELP)

    @router.message(Command("stats"))
    async def cmd_stats(message: Message):
        stats = repo.stats(message.chat.id)
        if not stats:
            await message.answer("Пока пусто. Пришлите первое сообщение на разбор.")
            return
        total = sum(stats.values())
        lines = [f"<b>Всего разобрано:</b> {total}", ""]
        for code, n in stats.items():
            lines.append(f"{CATEGORIES.get(code, code)}: {n} ({n * 100 // total}%)")
        lines += ["", f"{URGENCY_ICON['high']} Срочных: {repo.urgent_count(message.chat.id)}"]
        await message.answer("\n".join(lines))

    @router.message(Command("last"))
    async def cmd_last(message: Message, command: CommandObject):
        try:
            limit = int(command.args) if command.args else 5
        except ValueError:
            await message.answer("Укажите число: /last 5")
            return
        limit = max(1, min(limit, 20))
        records = repo.last(message.chat.id, limit)
        if not records:
            await message.answer("Пока пусто. Пришлите первое сообщение на разбор.")
            return
        blocks = []
        for r in records:
            blocks.append(f"<b>#{r.id}</b> {r.created_at[:16].replace('T', ' ')} "
                          f"{URGENCY_ICON.get(r.urgency, '')} {CATEGORIES.get(r.category, r.category)}\n"
                          f"{escape(r.summary)}\n→ {escape(r.next_step)}")
        await message.answer("\n\n".join(blocks))

    @router.message(Command("export"))
    async def cmd_export(message: Message):
        if not repo.stats(message.chat.id):
            await message.answer("Выгружать пока нечего.")
            return
        data = repo.export_csv(message.chat.id)
        name = f"razbor_soobshchenij_{date.today().isoformat()}.csv"
        await message.answer_document(BufferedInputFile(data, filename=name),
                                      caption="Все разборы. Разделитель «;», открывается в Excel.")

    @router.message(F.text.startswith("/"))
    async def unknown_command(message: Message):
        await message.answer("Такой команды нет. Список: /help")

    @router.message(F.text | F.caption)
    async def on_text(message: Message):
        text = message.text or message.caption or ""
        if client is None:
            await message.answer(f"Разбор недоступен: {escape(client_error)}\n"
                                 "Команды /stats, /last и /export работают.")
            return
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        try:
            result = await asyncio.to_thread(classify, client, text, retries)
        except ParseError as e:
            log.warning("Битый ответ модели: %s", e)
            await message.answer("Модель ответила не по формату даже после повторов. Попробуйте ещё раз.")
            return
        except AIError as e:
            await message.answer(f"Ошибка ИИ: {escape(str(e))}")
            return
        record_id = repo.add(message.chat.id, text, result.category, result.urgency,
                             result.summary, result.next_step, provider)
        await message.answer(f"{format_result(result)}\n\n<i>Сохранено под №{record_id}</i>")

    @router.message()
    async def other(message: Message):
        await message.answer("Я разбираю только текст. Пришлите или перешлите сообщение текстом.")

    return router
