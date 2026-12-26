"""Minimise private fixture admin metadata; no real check payload storage."""
import ipaddress,os,re
from cryptography.fernet import Fernet

LONG_DIGITS=re.compile(r'(?<!\d)(?:\d[ -]?){4,}\d(?!\d)')
def last4(value):
    if not isinstance(value,str) or len(value)<=4: return '••••'
    return '•••• '+value[-4:]
def clean_reason(value):
    value=''.join(c if c.isprintable() else ' ' for c in value).strip()
    return LONG_DIGITS.sub(lambda m:last4(''.join(c for c in m.group() if c.isdigit())),value)[:240]
def audit_peer(peer):
    try: canonical=str(ipaddress.ip_address(peer))
    except ValueError: return 'unknown',None
    key=os.getenv('CHECKER_AUDIT_FERNET_KEY','')
    # Fail closed for malformed configured key. With no key, retain only the mask.
    encrypted=Fernet(key.encode()).encrypt(canonical.encode()).decode() if key else None
    return last4(canonical),encrypted
