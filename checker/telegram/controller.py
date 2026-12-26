"""Transport-neutral handlers. Nothing here accesses SQLite or external providers."""
import asyncio
from dataclasses import dataclass
from time import monotonic
from ..core import InvalidRequest, InsufficientCredits, Conflict
from ..providers import FIXTURES

MENU=('Проверить','Пополнить баланс','Мой баланс','История проверок','Поддержка','Информация')
INFO='Закрытый тестовый режим. Только синтетические сценарии и тестовые кредиты. Оценка реального риска не выполняется. Не отправляйте личные данные или платёжные реквизиты.'
NOTICE='Результаты носят информационный характер. Это синтетическая симуляция, не реальные проверки.'
LABELS={'OK':'синтетический OK','RISK':'синтетический RISK','UNAVAILABLE':'UNAVAILABLE — тестовые кредиты не списаны'}

@dataclass(frozen=True,slots=True)
class HistoryView:
    text: str
    previous: int|None
    next: int|None
    batches: tuple[str,...]

class Controller:
    def __init__(self,service,*,wait_seconds=30,interval=1.0):
        self.service=service; self.wait_seconds=wait_seconds; self.interval=interval

    async def start(self,uid):
        await self.service.open_account(uid)
        return INFO+'\nВыберите действие в меню.'

    async def check_prompt(self,uid):
        price=await self.service.price(uid)
        return (f'Отправьте тестовые данные, каждое с новой строки. Одна строка — одна задача. '
                f'Стоимость одной задачи — {price} тестовых кредитов. Денежных списаний нет.\n\n'
                +'Разрешённые сценарии:\n'+'\n'.join(FIXTURES))

    async def balance(self,uid):
        balance=await self.service.open_account(uid)
        return f"Доступно: {balance['available']} тестовых кредитов.\nВ резерве: {balance['held']}."

    async def topup(self,uid):
        await self.service.open_account(uid)
        return 'Реальные пополнения отключены. При первом входе автоматически начисляются 100 тестовых кредитов, только один раз.'

    async def history(self,uid,page=0):
        await self.service.open_account(uid)
        result=await self.service.history(uid,page)
        lines=['История тестовых пакетов']
        for item in result['items']:
            lines.append(f"• {item['id'][:8]} — {item['complete']}/{item['total']}, списано {item['spent']} тест. кр.")
        if not result['items']: lines.append('На этой странице пакетов нет.')
        lines.append(f'Страница {page+1}')
        return HistoryView('\n'.join(lines),page-1 if page else None,page+1 if result['has_next'] and page<1000 else None,tuple(item['id'] for item in result['items']))

    async def detail(self,uid,batch):
        try: result=await self.service.report(uid,batch)
        except InvalidRequest: return 'Тестовый пакет не найден.'
        if result['complete']!=result['total']:
            return f"Обработано: {result['complete']} / {result['total']}. Пакет ещё в очереди."
        return self.format_report(result,await self.service.balance(uid))

    async def batch(self, uid, message_id, text, send, edit):
        """Send one progress message; edit the same message up to a bounded deadline."""
        try:
            batch=await self.service.submit(uid,message_id,text)
        except InsufficientCredits:
            await send('Недостаточно тестовых кредитов.'); return
        except Conflict:
            await send('Запрос с этим ID уже существует с другими данными.'); return
        except InvalidRequest:
            await send('Пакет отклонён. Проверьте список разрешённых сценариев, предел строк и отсутствие дублей.'); return
        progress=await send('Тестовый пакет принят. Выполняется…')
        deadline=monotonic()+self.wait_seconds
        last_count=-1
        while True:
            result=await self.service.report(uid,batch)
            if result['complete']==result['total']:
                balance=await self.service.balance(uid)
                await edit(progress,self.format_report(result,balance)); return
            if monotonic()>=deadline:
                await edit(progress,'Пакет остаётся в локальной очереди. Результат можно посмотреть в истории.'); return
            if result['complete']!=last_count:
                await edit(progress,f"Обработано: {result['complete']} / {result['total']}")
                last_count=result['complete']
            await asyncio.sleep(self.interval)

    @staticmethod
    def format_report(report,balance):
        lines=['Результаты тестовой симуляции']
        for i,task in enumerate(report['tasks'],1):
            lines.append(f"{i}. •••• {task['fixture'][-4:]} — {LABELS[task['result']]}")
        successful=sum(t['result'] in ('OK','RISK') for t in report['tasks'])
        lines += ['',f"Всего запросов: {report['total']}.",f'Успешно обработано: {successful}.',
                  f"Списано: {report['spent']} тестовых кредитов.",f"Остаток: {balance['available']} тестовых кредитов.",NOTICE]
        return '\n'.join(lines)
