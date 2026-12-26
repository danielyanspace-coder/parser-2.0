"""Actual Aiogram Dispatcher; all Telegram HTTP methods intercepted by a fake session."""
import unittest
from datetime import datetime,timezone
from unittest.mock import AsyncMock,Mock
from types import SimpleNamespace
try:
    from aiogram import Bot
    from aiogram.client.session.base import BaseSession
    from aiogram.methods import SendMessage,EditMessageText,AnswerCallbackQuery
    from aiogram.types import Message,Update
    from checker.telegram.app import make_dispatcher
    HAS_AIOGRAM=True
except ModuleNotFoundError as e:
    if e.name!='aiogram': raise
    HAS_AIOGRAM=False
from checker.telegram.controller import Controller

if HAS_AIOGRAM:
    class FakeSession(BaseSession):
        def __init__(self): super().__init__(); self.methods=[]
        async def close(self): pass
        async def stream_content(self,*args,**kwargs):
            if False: yield b''
        async def make_request(self,bot,method,timeout=None):
            self.methods.append(method)
            if isinstance(method,AnswerCallbackQuery): return True
            if isinstance(method,(SendMessage,EditMessageText)):
                return Message.model_validate({'message_id':method.message_id if isinstance(method,EditMessageText) else 999,
                    'date':datetime.now(timezone.utc),'chat':{'id':int(method.chat_id),'type':'private'},'text':method.text},context={'bot':bot})
            raise AssertionError(type(method))

@unittest.skipUnless(HAS_AIOGRAM,'aiogram not installed')
class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service=Mock(); self.service.config=SimpleNamespace(allowed_users=frozenset({111})); self.service.open_account=AsyncMock(return_value={'available':100,'held':0}); self.service.price=AsyncMock(return_value=20)
        self.service.submit=AsyncMock(return_value='a'*32); self.service.report=AsyncMock(return_value={'complete':1,'total':1,'spent':20,'tasks':[{'fixture':'fixture-alpha','result':'OK'}]}); self.service.balance=AsyncMock(return_value={'available':80})
        self.service.history=AsyncMock(return_value={'items':[{'id':'a'*32,'complete':1,'total':1,'spent':20}],'has_next':False})
        self.session=FakeSession(); self.bot=Bot('12345:FakeToken',session=self.session); self.dp=make_dispatcher(self.service,Controller(self.service)); self.addAsyncCleanup(self.bot.session.close)
    async def message(self,mid,text,uid=111,chat_type='private',chat_id=None):
        data={'update_id':mid,'message':{'message_id':mid,'date':datetime.now(timezone.utc),'chat':{'id':uid if chat_id is None else chat_id,'type':chat_type},'from':{'id':uid,'is_bot':False,'first_name':'Tester'},'text':text}}
        await self.dp.feed_update(self.bot,Update.model_validate(data,context={'bot':self.bot}))
    async def callback(self,data,uid=111):
        update=Update.model_validate({'update_id':90,'callback_query':{'id':'q1','from':{'id':uid,'is_bot':False,'first_name':'Tester'},'chat_instance':'fake','data':data,'message':{'message_id':999,'date':datetime.now(timezone.utc),'chat':{'id':uid,'type':'private'},'text':'history'}}},context={'bot':self.bot})
        await self.dp.feed_update(self.bot,update)
    async def test_start_check_submit_real_routing(self):
        await self.message(1,'/start'); await self.message(2,'Проверить'); await self.message(3,'fixture-alpha')
        self.service.submit.assert_awaited_once_with(111,3,'fixture-alpha')
        self.assertEqual([type(m).__name__ for m in self.session.methods],['SendMessage','SendMessage','SendMessage','EditMessageText'])
        self.assertEqual(self.session.methods[-1].message_id,999)
        self.assertIn('•••• lpha',self.session.methods[-1].text)
    async def test_unauthorized_and_group_ignored(self):
        await self.message(1,'/start',uid=222); await self.message(2,'/start',chat_type='group',chat_id=-100)
        self.assertEqual(self.session.methods,[]); self.service.open_account.assert_not_awaited()
    async def test_history_and_detail_callback(self):
        await self.message(1,'История проверок'); await self.callback('cb:'+'a'*32); await self.callback('ch:0')
        self.assertEqual([type(m).__name__ for m in self.session.methods],['SendMessage','AnswerCallbackQuery','EditMessageText','AnswerCallbackQuery','EditMessageText'])
        self.assertIn('История',self.session.methods[-1].text); self.service.report.assert_awaited_once_with(111,'a'*32)
