from dataclasses import dataclass
import os

@dataclass(frozen=True, slots=True)
class Config:
    token: str
    allowed_users: frozenset[int]
    identity_key: bytes
    db_path: str = 'checker-telegram.db'
    mode: str = 'stub'
    max_batch: int = 5
    worker_interval: float = 1.0
    wait_seconds: float = 30.0

    def __post_init__(self):
        if not self.token: raise ValueError('CHECKER_BOT_TOKEN is required')
        if not 1 <= len(self.allowed_users) <= 10 or any(type(i) is not int or i <= 0 or i >= 2**63 for i in self.allowed_users):
            raise ValueError('CHECKER_TEST_TELEGRAM_IDS must contain 1–10 positive Telegram IDs')
        if len(self.identity_key)<32: raise ValueError('CHECKER_IDENTITY_KEY must be at least 32 bytes')
        if self.mode not in ('stub','mock'): raise ValueError('only stub/mock mode is supported')
        if type(self.max_batch) is not int or not 1<=self.max_batch<=5: raise ValueError('max_batch must be 1..5')
        if not .25<=self.worker_interval<=5 or not 1<=self.wait_seconds<=60: raise ValueError('invalid test timing')

    @classmethod
    def from_env(cls):
        try: users=frozenset(int(x.strip()) for x in os.environ.get('CHECKER_TEST_TELEGRAM_IDS','').split(',') if x.strip())
        except ValueError: raise ValueError('invalid CHECKER_TEST_TELEGRAM_IDS') from None
        return cls(token=os.environ.get('CHECKER_BOT_TOKEN',''),allowed_users=users,
                   identity_key=os.environ.get('CHECKER_IDENTITY_KEY','').encode(),
                   db_path=os.environ.get('CHECKER_DB_PATH','checker-telegram.db'),
                   mode=os.environ.get('CHECKER_MODE','stub'),max_batch=int(os.environ.get('CHECKER_MAX_BATCH','5')),
                   worker_interval=float(os.environ.get('CHECKER_WORKER_INTERVAL','1')),
                   wait_seconds=float(os.environ.get('CHECKER_WAIT_SECONDS','30')))
