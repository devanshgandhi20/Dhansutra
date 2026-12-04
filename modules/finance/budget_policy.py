"""PH2.6 pure month-policy resolution. No database imports or writes."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import re
from typing import Mapping, Sequence

ZERO = Decimal('0.00')
MONTH_RE = re.compile(r'[0-9]{4}-(0[1-9]|1[0-2])', re.ASCII)


def month_index(value: str) -> int:
    if not isinstance(value, str) or not MONTH_RE.fullmatch(value):
        raise ValueError('Invalid budget month')
    year, month = map(int, value.split('-'))
    if year < 1 or year > 9999:
        raise ValueError('Invalid budget year')
    return year * 12 + month - 1


def month_date(value: str) -> date:
    month_index(value)
    return date.fromisoformat(value + '-01')


def current_budget_month() -> str:
    # One authoritative server calendar for activation and write cutoffs.
    return datetime.now(timezone.utc).strftime('%Y-%m')


@dataclass(frozen=True)
class Policy:
    id: int
    month: str
    base: Decimal
    enabled: bool = True
    rollover: bool = False


@dataclass(frozen=True)
class Resolved:
    source: Policy
    carry: Decimal = ZERO

    @property
    def base(self):
        return self.source.base if self.source.enabled else ZERO

    @property
    def effective(self):
        return self.base + self.carry


def resolve_policy(events: Sequence[Policy], expenses: Mapping[int, Decimal],
                   activation: str, target: str) -> Resolved | None:
    """Resolve one category; expenses are indexed by actual calendar month.

    Only post-activation allowance can roll forward. Work scales with event and
    populated expense months, not with the number of empty intervening months.
    Future results are projections using currently recorded dated expenses.
    """
    start, end = month_index(activation), month_index(target)
    indexed = {}
    for event in events:
        index = month_index(event.month)
        if index in indexed:
            raise ValueError('Duplicate budget policy month')
        if not event.base.is_finite() or event.base <= ZERO:
            raise ValueError('Invalid stored budget amount')
        if not event.enabled and event.rollover:
            raise ValueError('Disabled policy cannot roll over')
        indexed[index] = event
    if end < start:
        exact = indexed.get(end)
        return Resolved(exact) if exact else None

    earlier = [i for i in indexed if i < start]
    policy = indexed[max(earlier)] if earlier else None
    carry = ZERO
    cursor = start
    relevant = sorted({end} | {i for i in indexed if start <= i <= end}
                      | {i for i in expenses if start <= i < end})
    for i in relevant:
        if policy and policy.enabled and policy.rollover:
            carry += policy.base * (i - cursor)
        else:
            carry = ZERO
        if i in indexed:
            policy = indexed[i]
        if not policy or not policy.enabled or not policy.rollover:
            carry = ZERO
        if i == end:
            return Resolved(policy, carry) if policy else None
        if policy and policy.enabled and policy.rollover:
            carry = max(ZERO, carry + policy.base - expenses.get(i, ZERO))
        cursor = i + 1
    raise AssertionError('Unreachable budget resolution')
