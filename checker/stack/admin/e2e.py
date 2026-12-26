"""Optional Playwright run on disposable loopback test DB, no production data."""
import asyncio,base64,json,os,secrets,subprocess,sys,time
from pathlib import Path
import httpx
from playwright.sync_api import sync_playwright,expect
from sqlalchemy.engine import make_url
from ..db import PGStore
from .auth import password_hash,totp_code

URL=os.environ['CHECKER_TEST_PG_URL']
if os.getenv('CHECKER_RUN_DESTRUCTIVE_TESTS')!='1' or make_url(URL).database!='checker_test': raise SystemExit('disposable test DB required')
async def seed():
    s=PGStore(URL)
    try:
        await s.settings(price=20,paused=False); await s.credit('test-browserfixture',100,'test-browserfixture-seed'); await s.submit('test-browserfixture','browser-batch',['fixture-alpha'])
    finally: await s.close()

def main():
    asyncio.run(seed()); secret=base64.b32encode(secrets.token_bytes(20)).decode(); password=secrets.token_urlsafe(24)
    origin='http://127.0.0.1:58001'; config=[{'name':'e2esuper','role':'superadmin','password_hash':password_hash(password),'totp_secret':secret}]
    env={**os.environ,'CHECKER_PG_URL':URL,'CHECKER_REDIS_URL':os.environ['CHECKER_TEST_REDIS_URL'],'CHECKER_ADMIN_USERS_JSON':json.dumps(config),'CHECKER_ADMIN_ORIGIN':origin,'CHECKER_ADMIN_INSECURE_LOCAL':'1'}
    proc=subprocess.Popen([sys.executable,'-m','uvicorn','checker.stack.api:app','--host','127.0.0.1','--port','58001'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                if httpx.get(origin+'/admin-ui/',timeout=.5,trust_env=False).status_code==200: break
            except httpx.HTTPError: pass
            time.sleep(.2)
        else: raise RuntimeError('API or built frontend did not become ready')
        with sync_playwright() as p:
            options={'headless':True,'args':['--no-sandbox','--disable-dev-shm-usage','--no-proxy-server'] }
            if os.getenv('CHECKER_BROWSER_EXECUTABLE'): options['executable_path']=os.environ['CHECKER_BROWSER_EXECUTABLE']
            if os.getenv('CHECKER_BROWSER_EXTRA_ARGS'): options['args']+=json.loads(os.environ['CHECKER_BROWSER_EXTRA_ARGS'])
            browser=p.chromium.launch(**options); page=browser.new_page(viewport={'width':1366,'height':900}); page.goto(origin+'/admin-ui/')
            page.get_by_label('Логин').fill('e2esuper');page.get_by_label('Пароль').fill(password);page.get_by_label('Код 2FA').fill(totp_code(secret,int(time.time())//30));page.get_by_role('button',name='Войти').click()
            expect(page.get_by_role('heading',name='Обзор')).to_be_visible(timeout=10000);expect(page.get_by_text('Тестовые аккаунты',exact=True)).to_be_visible(timeout=10000)
            if os.getenv('CHECKER_SCREENSHOT_PATH'): page.screenshot(path=os.environ['CHECKER_SCREENSHOT_PATH'],full_page=True)
            page.get_by_role('button',name='Настройки',exact=True).click();page.get_by_label('Цена задачи (тестовые кредиты)').fill('21');page.get_by_label('Причина',exact=True).fill('E2E test only');page.get_by_role('button',name='Сохранить').click();expect(page.get_by_text('Настройки сохранены.')).to_be_visible()
            page.get_by_role('button',name='Пользователи',exact=True).click();page.get_by_label('Поиск по тестовому идентификатору').fill('test-browserfixture');page.get_by_role('button',name='test-browserfixtur…').click();expect(page.get_by_role('heading',name='История пакетов')).to_be_visible();page.get_by_label('Запретить новые задачи').check();page.get_by_label('Причина ограничения').fill('E2E restriction');page.get_by_role('button',name='Сохранить ограничения').click();expect(page.get_by_text('Приём новых задач заблокирован',exact=False)).to_be_visible();page.get_by_label('Запретить новые задачи').uncheck();page.get_by_label('Причина ограничения').fill('E2E release restriction');page.get_by_role('button',name='Сохранить ограничения').click();expect(page.get_by_text('Приём новых задач разрешён',exact=False)).to_be_visible();page.get_by_label('Корректировка, тест. кр.').fill('20');page.get_by_label('Причина',exact=True).fill('E2E synthetic adjustment');page.get_by_role('button',name='Применить').click();expect(page.get_by_text('E2E synthetic adjustment',exact=True)).to_be_visible();page.get_by_role('button',name='Аудит',exact=True).click();expect(page.get_by_text('E2E synthetic adjustment')).to_be_visible();page.get_by_role('button',name='Настройки',exact=True).click();page.get_by_label('Причина',exact=True).fill('E2E emergency');page.get_by_role('button',name='Аварийная остановка и освобождение резервов').click();expect(page.get_by_text('Освобождено резервов: 1')).to_be_visible();page.get_by_label('Причина',exact=True).fill('E2E reset');page.get_by_role('button',name='Сброс аварийной блокировки').click();expect(page.get_by_text('Блокировка сброшена; очередь остаётся на паузе.')).to_be_visible();page.get_by_role('button',name='Уведомления',exact=True).click();expect(page.get_by_text('Локальный журнал')).to_be_visible();page.get_by_role('button',name='Выйти').click();expect(page.get_by_role('button',name='Войти')).to_be_visible();browser.close()
        print('PLAYWRIGHT E2E OK: login + 2FA, dashboard, settings, account suspension/release, test adjustment, history, audit, emergency stop/reset, local notifications, logout')
    finally: proc.terminate(); proc.wait(timeout=10)

if __name__=='__main__': main()
