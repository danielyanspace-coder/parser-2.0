"""Generate private admin config locally; never commit the printed secrets."""
import base64,getpass,json,re,secrets
from .auth import password_hash,ROLES

def main():
    name=input('Логин (a-z, 0-9, _,-): ').strip(); role=input('Роль (superadmin/admin/viewer): ').strip()
    if not re.fullmatch(r'[a-z0-9_-]{1,32}',name) or role not in ROLES: raise SystemExit('Неверные параметры')
    p=getpass.getpass('Пароль (не менее 14 символов): ')
    if len(p)<14 or p!=getpass.getpass('Повторите пароль: '): raise SystemExit('Пароль не совпадает или короткий')
    secret=base64.b32encode(secrets.token_bytes(20)).decode(); user={'name':name,'role':role,'password_hash':password_hash(p),'totp_secret':secret}
    print('Секрет для приложения TOTP (не передавать):',secret)
    print("CHECKER_ADMIN_USERS_JSON='"+json.dumps([user],separators=(',',':'))+"'")

if __name__=='__main__': main()
