from checker.stack.db import execute
from checker.stack.policies import RESET_DEFAULTS

async def reset_runtime_settings(c):
    for key,value in RESET_DEFAULTS.items():
        await execute(c,'UPDATE settings SET value=:value WHERE key=:key',key=key,value=value)
    await execute(c,'TRUNCATE notification_outbox RESTART IDENTITY')
