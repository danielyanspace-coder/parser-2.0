"""Bounded runtime controls for the closed synthetic fixture lab."""
ALERT_CODES = (
    'postgres_down', 'redis_down', 'fixture_provider_down', 'queue_capacity',
    'error_surge', 'ledger_mismatch', 'fixture_burst', 'worker_missing', 'host_load',
    'retention_error', 'daily_qa_report',
)

# (default, minimum, maximum); time units are explicit in the key.
RULES = {
    'credit_min': (1, 1, 100000),
    'credit_max': (100000, 1, 100000),
    'per_user_running': (1, 1, 2),
    'provider_timeout_ms': (2000, 100, 30000),
    'task_timeout_ms': (30000, 1000, 120000),
    'captcha_timeout_ms': (10000, 100, 60000),  # reserved; no CAPTCHA transport
    'task_retry_attempts': (3, 1, 5),
    'task_retry_base_ms': (1000, 100, 30000),
    'task_retry_max_ms': (30000, 100, 120000),
    'notify_retry_attempts': (5, 1, 10),
    'notify_retry_base_ms': (5000, 1000, 60000),
    'notify_retry_max_ms': (300000, 1000, 3600000),
    **{'notify_' + code: (1, 0, 1) for code in ALERT_CODES},
}
DEFAULTS = {key: rule[0] for key, rule in RULES.items()}
RESET_DEFAULTS = {'price': 20, 'paused': 0, 'emergency': 0, 'maintenance': 0,
                  'max_batch': 5, 'max_running': 2, **DEFAULTS}


def validate_settings(values):
    for key, (_, lo, hi) in RULES.items():
        v = values[key]
        if type(v) is not int or not lo <= v <= hi:
            raise ValueError(f'invalid {key}')
    for low, high in (
        ('credit_min', 'credit_max'), ('provider_timeout_ms', 'task_timeout_ms'),
        ('task_retry_base_ms', 'task_retry_max_ms'), ('notify_retry_base_ms', 'notify_retry_max_ms'),
    ):
        if values[low] > values[high]:
            raise ValueError(f'{low} must not exceed {high}')


def backoff_ms(attempt, base, cap):
    return min(cap, base * (2 ** max(0, min(attempt - 1, 20))))
