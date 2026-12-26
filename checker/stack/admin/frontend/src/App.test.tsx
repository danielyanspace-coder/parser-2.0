// @vitest-environment jsdom
import {describe,it,expect,vi} from 'vitest';import{render,screen,fireEvent,cleanup}from'@testing-library/react';import{Dashboard,Login,SettingsForm,ExternalReceipts}from'./App';import{afterEach}from'vitest';
afterEach(()=>{cleanup();vi.unstubAllGlobals()});
describe('fixture console',()=>{it('shows actual fixture metrics and no inferred worker count',()=>{render(<Dashboard data={{users:{total:3,active:1,day:1,week:2,month:3},tasks:{total:5,successful:4,unsuccessful:1,mean_ms:20},finance:{consumed:80},queue:{queued:1,running:0,dead_letters:0,p50_ms:15,p95_ms:25,p99_ms:30},streams:{pending:0},trend:[],infra:{postgres:'ok',redis:'ok'}}}/>);expect(screen.getByText('Тестовые аккаунты')).toBeTruthy();expect(screen.getByText('Нет heartbeat')).toBeTruthy();expect(screen.getByText('Тестовые кредиты, не деньги')).toBeTruthy()});it('submits username, password and 2FA code',async()=>{const fetchMock=vi.fn().mockResolvedValue({ok:true,json:async()=>({name:'operator',role:'viewer',csrf:'csrf'})});vi.stubGlobal('fetch',fetchMock);const onLogin=vi.fn();render(<Login onLogin={onLogin}/>);fireEvent.change(screen.getByLabelText('Логин'),{target:{value:'operator'}});fireEvent.change(screen.getByLabelText('Пароль'),{target:{value:'password'}});fireEvent.change(screen.getByLabelText('Код 2FA'),{target:{value:'123456'}});fireEvent.click(screen.getByRole('button',{name:'Войти'}));await vi.waitFor(()=>expect(onLogin).toHaveBeenCalled());expect(JSON.parse(fetchMock.mock.calls[0][1].body).code).toBe('123456')})});

it('sends policy values and notification toggles through audited PATCH',async()=>{
 const initial={price:20,paused:0,emergency:0,maintenance:0,max_batch:5,max_running:2,credit_min:1,credit_max:100000,per_user_running:1,provider_timeout_ms:2000,task_timeout_ms:30000,captcha_timeout_ms:10000,task_retry_attempts:3,task_retry_base_ms:1000,task_retry_max_ms:30000,notify_retry_attempts:5,notify_retry_base_ms:5000,notify_retry_max_ms:300000,notify_worker_missing:1};
 const fetchMock=vi.fn().mockResolvedValue({ok:true,json:async()=>({...initial,credit_min:10,notify_worker_missing:0})});
 vi.stubGlobal('fetch',fetchMock);
 render(<SettingsForm session={{name:'operator',role:'admin',csrf:'csrf'}} initial={initial}/>);
 fireEvent.change(screen.getByLabelText('Минимум тестового пополнения'),{target:{value:'10'}});
 fireEvent.click(screen.getByLabelText('Нет heartbeat'));
 fireEvent.change(screen.getByLabelText('Причина'),{target:{value:'QA policy'}});
 fireEvent.submit(screen.getByRole('button',{name:'Сохранить'}).closest('form')!);
 await vi.waitFor(()=>expect(fetchMock).toHaveBeenCalled());
 const body=JSON.parse(fetchMock.mock.calls[0][1].body);
 expect(body.credit_min).toBe(10);expect(body.notification_types.worker_missing).toBe(false);expect(body.reason).toBe('QA policy');
});

it('displays exact external amounts separately and testnet environment',async()=>{
 const data={items:[],has_next:false,enabled:['cryptobot'],config_error:false,summary:{counts:[],receipts:[{provider:'cryptobot',environment:'testnet',currency:'USDT',count:1,face_total:'10.123456789012345678',gross_received:'10.123456789012345678'}],fees:[],refunds:[],unknown_fees:1}};
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,json:async()=>data}));
 render(<ExternalReceipts session={{name:'operator',role:'viewer',csrf:'csrf'}}/>);
 await screen.findByText('10.123456789012345678 USDT');
 expect(screen.getByText('cryptobot · testnet · 1 квитанций')).toBeTruthy();
 expect(screen.queryByText('CSV квитанций')).toBeNull();
 expect(screen.queryByText('Сверить готовые счета')).toBeNull();
});
