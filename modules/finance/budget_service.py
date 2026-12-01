"""PH2.6 budget reads and atomic configuration writes; ledger remains read-only."""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import extract, func, or_
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from modules.finance.budget_policy import (
    ZERO, Policy, current_budget_month, month_index, month_date, resolve_policy,
)
from modules.finance.models import Budget, BudgetPolicyMetadata, Category, Transaction, TransactionType
from modules.finance.schemas import BudgetEditorResponse, BudgetResponse, BudgetStatusResponse
from modules.users.models import User


def checked_month(value):
    try:
        month_index(value)
    except ValueError as exc:
        raise HTTPException(422, 'Invalid budget month') from exc
    return value


def activation_month(db: Session):
    value = db.query(BudgetPolicyMetadata.activation_month).filter(BudgetPolicyMetadata.id == 1).scalar()
    if value is None:
        raise HTTPException(503, 'Budget policy metadata missing; migration required')
    try:
        month_index(value)
    except ValueError as exc:
        raise HTTPException(503, 'Invalid budget policy metadata') from exc
    return value


def _events(rows):
    grouped = defaultdict(list)
    names = {}
    for b, c in rows:
        if b is None:
            continue
        if c is None or c.type != TransactionType.EXPENSE or not (c.is_system or c.user_id == b.user_id):
            raise HTTPException(409, 'Stored budget category requires reconciliation')
        grouped[b.category_id].append(Policy(b.id, b.month, b.limit_amount, b.is_enabled, b.rollover_enabled))
        names[b.category_id] = c.name
    return grouped, names


def _snapshot(db, user_id):
    # Revision and configuration rows in one SQL statement: never issue a token
    # for a different committed policy snapshot from the one shown to the user.
    rows = (db.query(User.budget_policy_revision, Budget, Category).select_from(User)
            .outerjoin(Budget, Budget.user_id == User.id)
            .outerjoin(Category, Category.id == Budget.category_id)
            .filter(User.id == user_id).order_by(Budget.category_id, Budget.month)
            .all())
    if not rows:
        raise HTTPException(404, 'User not found')
    grouped, names = _events([(b, c) for _, b, c in rows])
    return str(rows[0][0]), grouped, names


def _spending(db, user_id, categories, first, last):
    result = defaultdict(dict)
    if not categories:
        return result
    start = month_date(first)
    end_month = month_date(last)
    end = date(end_month.year, end_month.month, monthrange(end_month.year, end_month.month)[1])
    yr, mo = extract('year', Transaction.date), extract('month', Transaction.date)
    rows = (db.query(Transaction.category_id, yr, mo, func.sum(Transaction.amount))
            .filter(Transaction.user_id == user_id, Transaction.type == TransactionType.EXPENSE,
                    Transaction.category_id.in_(categories), Transaction.date >= start, Transaction.date <= end)
            .group_by(Transaction.category_id, yr, mo).all())
    for cid, year, month, amount in rows:
        result[cid][int(year) * 12 + int(month) - 1] = Decimal(amount)
    return result


def read_budget_editor(db: Session, user_id: int, month: str) -> BudgetEditorResponse:
    month = checked_month(month)
    activation = activation_month(db)
    now = current_budget_month()
    revision, grouped, names = _snapshot(db, user_id)
    spent = _spending(db, user_id, list(grouped), min(activation, month), month)
    configs, statuses = [], []
    for cid in sorted(grouped):
        try:
            resolved = resolve_policy(grouped[cid], spent[cid], activation, month)
        except ValueError as exc:
            raise HTTPException(409, 'Stored budget policy requires reconciliation') from exc
        if resolved is None:
            continue
        p = resolved.source
        config = BudgetResponse(id=p.id, user_id=user_id, category_id=cid, month=month,
                                source_month=p.month, limit_amount=resolved.base,
                                is_enabled=p.enabled, rollover_enabled=p.rollover,
                                rollover_amount=resolved.carry, effective_limit_amount=resolved.effective,
                                projected=month > now)
        configs.append(config)
        if not p.enabled:
            continue
        actual = spent[cid].get(month_index(month), ZERO)
        cap = resolved.effective
        statuses.append(BudgetStatusResponse(category_id=cid, category_name=names[cid], month=month,
                        source_month=p.month, base_limit_amount=resolved.base, rollover_enabled=p.rollover,
                        rollover_amount=resolved.carry, effective_limit_amount=cap, limit_amount=cap,
                        spent_amount=actual, remaining_amount=cap - actual,
                        usage_percentage=round(float(actual / cap * 100), 2), projected=month > now))
    return BudgetEditorResponse(month=month, activation_month=activation, current_month=now,
                                editable=month >= max(activation, now), revision=revision,
                                configs=configs, statuses=statuses, projected=month > now)


def save_budget_changes(db: Session, user_id: int, month: str, expected_revision: str, changes,
                        *, require_policy=False):
    """All budget writers share the user-row lock and monotonic revision.

    No writes on a no-op. Closed months cannot be edited. Return a materialized
    response built before commit; any failure rolls back the complete batch.
    """
    try:
        month = checked_month(month)
        user = (db.query(User).filter(User.id == user_id).populate_existing().with_for_update().first())
        if user is None:
            raise HTTPException(404, 'User not found')
        activation = activation_month(db)
        if month < max(activation, current_budget_month()):
            raise HTTPException(409, 'Closed budget months are read-only')
        if str(user.budget_policy_revision) != expected_revision:
            raise HTTPException(409, 'Budget configuration changed; reload before saving')
        ids = [c.category_id for c in changes]
        if len(ids) != len(set(ids)):
            raise HTTPException(422, 'Duplicate budget category in save')
        categories = (db.query(Category).filter(Category.id.in_(ids),
                      or_(Category.user_id == user_id, Category.is_system.is_(True))).all()) if ids else []
        if {c.id for c in categories} != set(ids):
            raise HTTPException(404, 'Selected category not found')
        if any(c.type != TransactionType.EXPENSE for c in categories):
            raise HTTPException(422, 'Budgets require expense categories')
        existing = (db.query(Budget).filter(Budget.user_id == user_id,
                    Budget.category_id.in_(ids), Budget.month <= month).order_by(Budget.month).all()) if ids else []
        latest = {b.category_id: b for b in existing}
        changed = False
        for change in changes:
            previous = latest.get(change.category_id)
            # Explicit disable of a never-budgeted category is a bulk no-op.
            if not change.is_enabled and previous is None:
                if require_policy:
                    raise HTTPException(409, 'No budget exists to disable')
                continue
            if (previous is not None and previous.is_enabled == change.is_enabled
                    and previous.rollover_enabled == change.rollover_enabled
                    and (not change.is_enabled or previous.limit_amount == change.limit_amount)):
                continue
            amount = change.limit_amount if change.is_enabled else previous.limit_amount
            if previous is not None and previous.month == month:
                previous.limit_amount = amount
                previous.is_enabled = change.is_enabled
                previous.rollover_enabled = change.rollover_enabled
            else:
                db.add(Budget(user_id=user_id, category_id=change.category_id, month=month,
                              limit_amount=amount, is_enabled=change.is_enabled,
                              rollover_enabled=change.rollover_enabled))
            changed = True
        if changed:
            user.budget_policy_revision += 1
            db.flush()
        # Recheck after work, before closing the transaction at a month boundary.
        if month < current_budget_month():
            raise HTTPException(409, 'Budget month closed during save; reload')
        response = read_budget_editor(db, user_id, month)
        if not response.editable or month < current_budget_month():
            raise HTTPException(409, 'Budget month closed during save; reload')
        db.commit()
        return response
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Budget save conflict; reload before saving') from exc
    except DBAPIError as exc:
        db.rollback()
        if getattr(exc.orig, 'pgcode', None) in ('40001', '40P01') or getattr(exc.orig, 'sqlstate', None) in ('40001', '40P01'):
            raise HTTPException(409, 'Concurrent budget save; reload before saving') from exc
        raise
    except Exception:
        db.rollback()
        raise
