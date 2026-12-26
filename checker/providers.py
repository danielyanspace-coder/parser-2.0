from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from time import perf_counter

class Status(StrEnum):
    OK = 'OK'
    RISK = 'RISK'
    UNAVAILABLE = 'UNAVAILABLE'

# Closed fixture catalogue. No personal identifiers, free text, or remote I/O.
FIXTURES = {'fixture-alpha': Status.OK, 'fixture-beta': Status.RISK,
            'fixture-gamma': Status.UNAVAILABLE, 'fixture-delta': Status.OK,
            'fixture-epsilon': Status.OK}

@dataclass(frozen=True, slots=True)
class CheckContext:
    task_id: int

@dataclass(frozen=True, slots=True)
class CheckResult:
    status: Status
    details: str = ''
    duration_ms: int = 0

class CheckProvider(Protocol):
    async def check(self, payload: str, context: CheckContext) -> CheckResult: ...
    async def healthcheck(self) -> bool: ...

class StubProvider:
    async def check(self, payload: str, context: CheckContext) -> CheckResult:
        return CheckResult(Status.UNAVAILABLE)
    async def healthcheck(self) -> bool:
        return False

class MockProvider:
    """Deterministic, strictly synthetic results, never a real risk signal."""
    async def check(self, payload: str, context: CheckContext) -> CheckResult:
        start = perf_counter()
        return CheckResult(FIXTURES[payload], 'synthetic fixture', int((perf_counter()-start)*1000))
    async def healthcheck(self) -> bool:
        return True

class BrowserProviderStub:
    """Intentionally disabled. No remote browser interaction is implemented."""
    async def check(self, payload: str, context: CheckContext) -> CheckResult:
        raise NotImplementedError('remote provider is disabled')
    async def healthcheck(self) -> bool:
        return False

class CaptchaSolver(Protocol):
    async def solve(self, image_bytes: bytes) -> str: ...
    async def healthcheck(self) -> bool: ...

class CaptchaSolverStub:
    async def solve(self, image_bytes: bytes) -> str:
        raise NotImplementedError('external CAPTCHA solving is disabled')
    async def healthcheck(self) -> bool:
        return False
