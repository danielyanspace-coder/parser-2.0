"""Aiogram transport for an explicitly allowlisted, private QA lab."""
import asyncio
from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           KeyboardButton, Message, ReplyKeyboardMarkup)
from ..core import Store
from .config import Config
from .controller import Controller, INFO, MENU
from .service import TestService

class Input(StatesGroup):
    waiting=State()

KEYBOARD=ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=MENU[i]),KeyboardButton(text=MENU[i+1])] for i in range(0,len(MENU),2)],resize_keyboard=True)

def history_keyboard(view):
    rows=[[InlineKeyboardButton(text=f'Пакет {batch[:8]}',callback_data=f'cb:{batch}')] for batch in view.batches]
    nav=[]
    if view.previous is not None: nav.append(InlineKeyboardButton(text='Назад',callback_data=f'ch:{view.previous}'))
    if view.next is not None: nav.append(InlineKeyboardButton(text='Далее',callback_data=f'ch:{view.next}'))
    if nav: rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None

async def safe_edit(message,text,**kwargs):
    try: await message.edit_text(text,**kwargs)
    except TelegramBadRequest as exc:
        if 'message is not modified' not in exc.message.lower(): raise

def make_router(service, controller):
    router=Router(name='checker-lab')
    router.message.filter(F.chat.type=='private',F.from_user.id.in_(service.config.allowed_users),F.from_user.id==F.chat.id)
    router.callback_query.filter(F.from_user.id.in_(service.config.allowed_users))

    @router.message(CommandStart())
    async def start(message:Message,state:FSMContext):
        await state.clear()
        await message.answer(await controller.start(message.from_user.id),reply_markup=KEYBOARD)

    @router.message(F.text.in_(MENU))
    async def menu(message:Message,state:FSMContext):
        uid=message.from_user.id
        if message.text==MENU[0]:
            await service.open_account(uid)
            await state.set_state(Input.waiting)
            await message.answer(await controller.check_prompt(uid),reply_markup=KEYBOARD)
            return
        await state.clear()
        if message.text==MENU[1]: text=await controller.topup(uid)
        elif message.text==MENU[2]: text=await controller.balance(uid)
        elif message.text==MENU[3]:
            view=await controller.history(uid)
            await message.answer(view.text,reply_markup=history_keyboard(view)); return
        elif message.text==MENU[4]: text='По вопросам тестовой симуляции обратитесь к администратору, который предоставил доступ. Не отправляйте реквизиты или личные данные.'
        else: text=INFO
        await message.answer(text,reply_markup=KEYBOARD)

    @router.message(StateFilter(Input.waiting),F.text)
    async def batch(message:Message):
        async def send(text): return await message.answer(text)
        async def edit(progress,text): await safe_edit(progress,text)
        await controller.batch(message.from_user.id,message.message_id,message.text,send,edit)

    @router.message()
    async def fallback(message:Message):
        await message.answer('Выберите действие в меню. Используйте только синтетические сценарии.',reply_markup=KEYBOARD)

    @router.callback_query(F.data.regexp(r'^ch:(?:0|[1-9][0-9]{0,2}|1000)$'))
    async def history_callback(query:CallbackQuery):
        if not isinstance(query.message,Message) or query.message.chat.type!='private' or query.message.chat.id!=query.from_user.id:
            await query.answer(); return
        await query.answer()
        view=await controller.history(query.from_user.id,int(query.data[3:]))
        await safe_edit(query.message,view.text,reply_markup=history_keyboard(view))

    @router.callback_query(F.data.regexp(r'^cb:[0-9a-f]{32}$'))
    async def detail_callback(query:CallbackQuery):
        if not isinstance(query.message,Message) or query.message.chat.type!='private' or query.message.chat.id!=query.from_user.id:
            await query.answer(); return
        await query.answer()
        text=await controller.detail(query.from_user.id,query.data[3:])
        await safe_edit(query.message,text,reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='История',callback_data='ch:0')]]))

    @router.callback_query()
    async def invalid_callback(query:CallbackQuery): await query.answer()
    return router

def make_dispatcher(service,controller):
    dispatcher=Dispatcher(storage=MemoryStorage())
    dispatcher.include_router(make_router(service,controller))
    return dispatcher

async def main():
    config=Config.from_env()
    service=TestService(Store(config.db_path),config)
    controller=Controller(service,wait_seconds=config.wait_seconds)
    dispatcher=make_dispatcher(service,controller)
    bot=Bot(config.token)
    worker=asyncio.create_task(service.worker_loop(),name='fixture-worker')
    polling=asyncio.create_task(dispatcher.start_polling(bot,allowed_updates=['message','callback_query'],close_bot_session=False,tasks_concurrency_limit=10),name='telegram-polling')
    try:
        done,_=await asyncio.wait((worker,polling),return_when=asyncio.FIRST_COMPLETED)
        for task in done: task.result()
    finally:
        for task in (worker,polling): task.cancel()
        await asyncio.gather(worker,polling,return_exceptions=True)
        await bot.session.close()

if __name__=='__main__': asyncio.run(main())
