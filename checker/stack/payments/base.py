"""Exact-amount, fail-closed provider contracts."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import StrEnum
import json
import re
from urllib.parse import urlsplit
import httpx


class PaymentError(RuntimeError):
    """Stable safe error code, never a provider response, token or URL."""


class PaymentStatus(StrEnum):
    PENDING = 'pending'
    PAID = 'paid'
    EXPIRED = 'expired'
    FAILED = 'failed'
    UNDERPAID = 'underpaid'


@dataclass(frozen=True, slots=True)
class InvoiceResult:
    invoice_id: str
    pay_url: str = field(repr=False)
    expires_at: datetime
    status: PaymentStatus
    raw: dict = field(repr=False)
    address: str | None = field(default=None,repr=False)


@dataclass(frozen=True, slots=True)
class InvoiceSnapshot:
    invoice_id: str
    order_id: str
    amount: Decimal
    currency: str
    status: PaymentStatus
    paid_amount: Decimal | None
    paid_currency: str | None
    fee_amount: Decimal | None
    fee_currency: str | None
    final: bool
    provider_status: str
    expected_paid_amount: Decimal | None = None
    refund_status: str | None = None


ORDER_RE = re.compile(r'^[A-Za-z0-9_-]{1,128}$')
CURRENCY_RE = re.compile(r'^[A-Z][A-Z0-9]{1,11}$')


def order_id(value):
    if not isinstance(value, str) or not ORDER_RE.fullmatch(value):
        raise PaymentError('invalid_order_id')
    return value


def currency(value):
    if not isinstance(value, str) or not CURRENCY_RE.fullmatch(value):
        raise PaymentError('invalid_currency')
    return value


def money(value, *, zero=False):
    # Never accept floats, exponents from untrusted JSON or implicit rounding.
    if isinstance(value, bool) or not isinstance(value, (str, Decimal, int)):
        raise PaymentError('invalid_amount')
    if isinstance(value, str) and not re.fullmatch(r'[0-9]{1,13}(?:\.[0-9]{1,18})?', value):
        raise PaymentError('invalid_amount')
    try:
        x = Decimal(value)
        if not x.is_finite() or x < 0 or (not zero and x == 0) or x > Decimal('1000000000000') or x.as_tuple().exponent < -18:
            raise PaymentError('invalid_amount')
        return x
    except (InvalidOperation, ValueError):
        raise PaymentError('invalid_amount') from None


def optional_money(value):
    return None if value is None else money(value, zero=True)


def safe_url(value, hosts=None):
    if not isinstance(value, str) or len(value) > 2048:
        raise PaymentError('invalid_payment_url')
    try:
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.port not in (None, 443):
            raise PaymentError('invalid_payment_url')
        if hosts is not None and parsed.hostname not in hosts:
            raise PaymentError('invalid_payment_url')
    except ValueError:
        raise PaymentError('invalid_payment_url') from None
    return value


def parse_json(raw):
    def no_dupes(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                raise ValueError('duplicate JSON key')
            obj[k] = v
        return obj
    try:
        obj = json.loads(raw, object_pairs_hook=no_dupes, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if not isinstance(obj, dict):
            raise ValueError()
        return obj
    except (ValueError, UnicodeError, RecursionError):
        raise PaymentError('invalid_json') from None


def expiry(value):
    try:
        if isinstance(value, bool):
            raise ValueError()
        if isinstance(value, int):
            return datetime.fromtimestamp(value, timezone.utc)
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if d.tzinfo is None:
            raise ValueError()
        return d.astimezone(timezone.utc)
    except (AttributeError, ValueError, TypeError, OverflowError, OSError):
        raise PaymentError('invalid_expiration') from None


class PaymentProvider(ABC):
    name: str

    @abstractmethod
    async def create_invoice(self, user_id: int, amount: Decimal, currency: str,
                             order_id: str, **kwargs) -> InvoiceResult: ...

    @abstractmethod
    async def get_invoice_status(self, invoice_id: str) -> PaymentStatus: ...

    @abstractmethod
    async def verify_webhook(self, raw_body: bytes, headers: dict) -> bool: ...

    @abstractmethod
    async def healthcheck(self) -> bool: ...

    # Detailed authenticated lookup needed before journal settlement.
    async def get_invoice_details(self, invoice_id: str) -> InvoiceSnapshot:
        raise NotImplementedError

    def webhook_reference(self, raw_body: bytes) -> tuple[str, str] | None:
        raise NotImplementedError

    async def close(self):
        pass


class HTTPProvider(PaymentProvider):
    def __init__(self, client=None):
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(12, connect=5), follow_redirects=False, trust_env=False)
        self._own_client = client is None

    async def close(self):
        if self._own_client:
            await self.client.aclose()

    async def request(self, method, url, **kwargs):
        try:
            response = await self.client.request(method, url, **kwargs)
            if response.status_code != 200:
                raise PaymentError('provider_http_error')
            return parse_json(response.content)
        except httpx.HTTPError:
            raise PaymentError('provider_unavailable') from None

    async def get_invoice_status(self, invoice_id):
        return (await self.get_invoice_details(invoice_id)).status
