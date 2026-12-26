import asyncio
import os
from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.enums import ChatType
from store import Store, RateLimit

async def main():
    store = Store(os.environ.get("DB_PATH","data/reports.db"),os.environ["REPORT_SECRET"])
    bot = Bot(os.environ["TELEGRAM_BOT_TOKEN"])
    router = Router()
    @router.message(Command("start","help"))
    async def help(message: Message):
        if message.chat.type != ChatType.PRIVATE:
            return
        await message.answer("Сообщите о подозрительном сайте: /report phishing example.com\nКатегории: phishing, impersonation, fake-shop, other.\nНе отправляйте реквизиты, пароли или коды. Обращения рассматриваются вручную.")
    @router.message(Command("report"))
    async def report(message: Message):
        if message.chat.type != ChatType.PRIVATE or not message.from_user:
            return
        parts=(message.text or "").split()
        if len(parts)!=3:
            await message.answer("Формат: /report phishing example.com")
            return
        try:
            report_id, created = await asyncio.to_thread(store.submit,message.from_user.id,parts[1],parts[2])
        except ValueError:
            await message.answer("Некорректная категория или домен.")
        except RateLimit:
            await message.answer("Суточный лимит обращений исчерпан.")
        except Exception:
            await message.answer("Сервис временно недоступен.")
        else:
            await message.answer(f"Обращение №{report_id} "+("принято." if created else "уже существует.")+" Это не заключение о мошенничестве.")
    dispatcher=Dispatcher()
    dispatcher.include_router(router)
    try:
        await dispatcher.start_polling(bot)
    finally:
        await bot.session.close()

if __name__=="__main__":
    asyncio.run(main())
