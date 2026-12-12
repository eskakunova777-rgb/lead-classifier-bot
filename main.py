"""Точка входа.

python main.py                  запустить Telegram-бота (long polling)
python main.py --check          проверить настройки, ИИ и токен, ничего не запуская
python main.py --demo FILE      разобрать сообщения из файла в консоли и сохранить в базу
"""
import argparse
import asyncio
import logging
import sys
from pathlib import Path

from ai_client import AIError, AIUnavailable, build_client
from classifier import URGENCY_ICON, ParseError, classify
from config import load_settings
from db import Repository

DEMO_CHAT_ID = 0  # разборы из консоли хранятся отдельно от чатов Telegram


def make_client(settings):
    try:
        client = build_client(settings)
        return client, ""
    except AIUnavailable as e:
        return None, str(e)


def run_demo(settings, path: Path) -> int:
    client, error = make_client(settings)
    if client is None:
        print(f"ИИ недоступен: {error}")
        return 1
    repo = Repository(settings.db_path)
    blocks = [b.strip() for b in path.read_text(encoding="utf-8").split("\n---\n") if b.strip()]
    print(f"Провайдер: {client.label}\nСообщений: {len(blocks)}\n")
    for i, text in enumerate(blocks, 1):
        print(f"[{i}] {text[:110]}{'…' if len(text) > 110 else ''}")
        try:
            c = classify(client, text, settings.json_retries)
        except (ParseError, AIError) as e:
            print(f"    ошибка: {e}\n")
            continue
        rid = repo.add(DEMO_CHAT_ID, text, c.category, c.urgency, c.summary, c.next_step, client.label)
        print(f"    {URGENCY_ICON[c.urgency]} {c.category_label} | срочность: {c.urgency_label} | №{rid}\n"
              f"    суть: {c.summary}\n    шаг:  {c.next_step}\n")
    stats = repo.stats(DEMO_CHAT_ID)
    print("Итого в базе (консольный чат):", ", ".join(f"{k}={v}" for k, v in stats.items()))
    return 0


async def check_telegram(token: str) -> str:
    from aiogram import Bot
    bot = Bot(token)
    try:
        me = await bot.get_me()
        hook = await bot.get_webhook_info()
    finally:
        await bot.session.close()
    if hook.url:
        return (f"У бота @{me.username} включён webhook (его держит другой сервис, например n8n). "
                "Polling будет конфликтовать с ним. Возьмите отдельного бота "
                "или остановите сервис, который держит webhook. Сам webhook этот бот не снимает.")
    return f"ok:@{me.username}"


async def run_bot(settings) -> int:
    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    from handlers import COMMANDS, create_router

    status = await check_telegram(settings.telegram_token)
    if not status.startswith("ok:"):
        print(status)
        return 2
    client, error = make_client(settings)
    print(f"Бот {status[3:]} запущен. ИИ: {client.label if client else 'НЕТ, ' + error}")
    print(f"База: {settings.db_path.name}. Остановка: Ctrl+C")

    bot = Bot(settings.telegram_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(create_router(Repository(settings.db_path), client, error, settings.json_retries))
    await bot.set_my_commands(COMMANDS)
    await dp.start_polling(bot, handle_signals=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Бот-классификатор входящих сообщений")
    parser.add_argument("--check", action="store_true", help="проверить настройки и выйти")
    parser.add_argument("--demo", type=Path, metavar="FILE", help="разобрать сообщения из файла в консоли")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)

    try:
        settings = load_settings()
    except ValueError as e:
        print(f"Ошибка настроек: {e}")
        return 1

    if args.demo:
        return run_demo(settings, args.demo)

    if args.check:
        client, error = make_client(settings)
        print(f"ИИ: {client.label if client else 'недоступен: ' + error}")
        print(f"База: {settings.db_path.name}")
        if settings.telegram_token:
            try:
                status = asyncio.run(check_telegram(settings.telegram_token))
            except Exception as e:  # неверный токен, нет сети
                status = f"токен не принят: {e}"
            print(f"Telegram: {status[3:] + ' доступен' if status.startswith('ok:') else status}")
        else:
            print("Telegram: нет TELEGRAM_TOKEN в .env")
        return 0

    if not settings.telegram_token:
        print("Нет TELEGRAM_TOKEN в .env. Скопируйте .env.example в .env и впишите токен от @BotFather.")
        return 1
    try:
        return asyncio.run(run_bot(settings))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
