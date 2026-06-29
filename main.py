import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramRetryAfter,
    TelegramForbiddenError,
)

# --- Логирование ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("clean_bot")

# --- Конфиг ---
# Токен берём из переменной окружения, не хардкодим в код:
#   export BOT_TOKEN="123456:ABC-DEF..."
BOT_TOKEN = "8746760979:AAHjhciAzhaP0w7Ks2yQi7xO9WHgZlRwMD8"

# Пауза между удалениями, чтобы не словить Flood Control.
DELETE_DELAY = 0.05

router = Router()


async def delete_message_safe(bot: Bot, chat_id: int, message_id: int) -> bool:
    """
    Пытается удалить одно сообщение по ID.

    Возвращает:
        True  — сообщение реально удалено;
        False — по этому ID удалять нечего («дыра» от ранее удалённого поста).

    Сам разруливает Flood Control: если Telegram просит подождать,
    спим ровно столько, сколько он сказал, и повторяем попытку один раз.
    Ошибку прав (TelegramForbiddenError) НЕ глотаем — она всплывёт выше,
    чтобы не крутить впустую тысячи ID без прав на удаление.
    """
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
        return True
    except TelegramRetryAfter as e:
        logger.warning("Flood control: ждём %.1f c (id=%s)", e.retry_after, message_id)
        await asyncio.sleep(e.retry_after)
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
            return True
        except TelegramBadRequest:
            return False
    except TelegramBadRequest:
        # Сообщения с таким ID нет (уже удалено / не существовало) — это «дыра».
        return False


@router.channel_post(Command("clean"))
async def clean_handler(message: Message, command: CommandObject, bot: Bot) -> None:
    chat_id = message.chat.id
    command_id = message.message_id

    # 1. Валидируем аргумент. Берём первый токен после команды.
    args = (command.args or "").split()
    if not args or not args[0].isdigit():
        logger.info("Игнорирую /clean без корректного числа (chat=%s)", chat_id)
        # Сам пост с командой всё равно подчищаем, чтобы канал был чистым.
        await delete_message_safe(bot, chat_id, command_id)
        return

    target = int(args[0])
    if target <= 0:
        await delete_message_safe(bot, chat_id, command_id)
        return

    logger.info(
        "Чищу %s сообщений в чате %s (триггер id=%s)", target, chat_id, command_id
    )

    try:
        # 2. Сначала удаляем само сообщение с командой.
        await delete_message_safe(bot, chat_id, command_id)

        # 3. Идём по ID вниз, пропуская «дыры», пока не удалим target постов.
        deleted = 0
        current_id = command_id - 1

        while current_id > 0 and deleted < target:
            if await delete_message_safe(bot, chat_id, current_id):
                deleted += 1
            current_id -= 1
            await asyncio.sleep(DELETE_DELAY)

        logger.info("Готово: удалено %s/%s в чате %s", deleted, target, chat_id)

    except TelegramForbiddenError:
        logger.error(
            "Нет прав на удаление в чате %s. "
            "Сделай бота админом с правом 'Удаление сообщений'.",
            chat_id,
        )


async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("Не задана переменная окружения BOT_TOKEN.")

    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)

    logger.info("Бот запускается...")
    try:
        # aiogram сам подпишется на channel_post, т.к. есть такой хендлер.
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен.")
