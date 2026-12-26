"""A disposable local demonstration; no Telegram token or actual payment."""
import asyncio
import tempfile
from pathlib import Path
from .core import Store
from .providers import FIXTURES, StubProvider, MockProvider
from .worker import drain
import argparse

async def demo(mode):
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/'demo.db')
        account='test-demo'
        store.credit(account,100,'demo-credit')
        batch=store.submit(account,'demo-batch',list(FIXTURES))
        await drain(store,MockProvider() if mode=='mock' else StubProvider())
        report=store.report(account,batch)
        labels={'OK':'синтетический OK','RISK':'синтетический RISK','UNAVAILABLE':'нет результата; тестовые кредиты возвращены'}
        print('Результаты локальной симуляции (не реальные проверки)')
        for task in report['tasks']: print(f"{task['position']+1}. {task['fixture']} — {labels[task['result']]}")
        print(f"Завершено {report['complete']} / {report['total']}; израсходовано тестовых кредитов: {report['spent']}.")
        print('Остаток:',store.balance(account)); print('Сверка:',store.audit())

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Offline QA fixture demo')
    parser.add_argument('--mode',choices=('stub','mock'),default='stub')
    args=parser.parse_args()
    asyncio.run(demo(args.mode))
