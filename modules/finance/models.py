import enum
from datetime import datetime
from sqlalchemy import (
    Column,
    Integer,
    String,
    Numeric,
    Date,
    DateTime,
    Boolean,
    ForeignKey,
    Index,
    CheckConstraint,
    UniqueConstraint,
    Enum as SAEnum,
    func,
    text,
)
from sqlalchemy.orm import relationship
from core.database import Base

class AccountType(str, enum.Enum):
    BANK = "BANK"
    CASH = "CASH"
    CREDIT_CARD = "CREDIT_CARD"
    INVESTMENT = "INVESTMENT"
    GOAL_RESERVE = "GOAL_RESERVE"


class TransactionType(str, enum.Enum):
    INCOME = "INCOME"
    EXPENSE = "EXPENSE"
    TRANSFER = "TRANSFER"


class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    type = Column(SAEnum(AccountType, name="account_type_enum"), nullable=False)
    starting_balance = Column(Numeric(14, 2), default=0.00, nullable=False)
    current_market_value = Column(Numeric(14, 2), nullable=True)  # Used for investments
    # PH2.5: Ledger balance at the last explicit valuation.
    valuation_ledger_anchor = Column(Numeric(14, 2), nullable=True)
    anchor_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="accounts")
    recurring_transactions = relationship(
        "RecurringTransaction",
        foreign_keys="RecurringTransaction.account_id",
        back_populates="account",
        cascade="all, delete-orphan",
    )
    transactions = relationship(
        "Transaction",
        foreign_keys="Transaction.account_id",
        back_populates="account",
        cascade="all, delete-orphan",
    )
    valuation_members = relationship(
        "InvestmentValuationMember",
        back_populates="account",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class InvestmentValuationMember(Base):
    """Frozen signed ledger contributions in the latest investment snapshot.

    No transaction FK: deleting a transaction must not silently delete the
    historical membership that determines anchor rebasing.
    """
    __tablename__ = "investment_valuation_members"
    __table_args__ = (
        UniqueConstraint("account_id", "transaction_id", name="uq_ivm_account_transaction"),
        Index("ix_ivm_transaction_id", "transaction_id"),
    )
    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    transaction_id = Column(Integer, nullable=False)
    baseline_contribution = Column(Numeric(14, 2), nullable=False)
    account = relationship("Account", back_populates="valuation_members")


class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)  # Null = System standard
    name = Column(String(100), nullable=False)
    type = Column(SAEnum(TransactionType, name="category_type_enum"), nullable=False)
    icon = Column(String(50), default="tag")
    is_system = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="categories")
    transactions = relationship("Transaction", back_populates="category")


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        # Both indexes are created by Alembic revision a89f2d1e4c3b. The partial unique index is what
        # stops the same Gmail message (source_id) being saved twice for a user; manual entries have no source_id.
        Index(
            "ix_transactions_user_source_id", "user_id", "source_id",
            unique=True, postgresql_where=text("source_id IS NOT NULL"),
        ),
        Index("ix_transactions_user_date", "user_id", "date"),
        CheckConstraint(
            "income_period IS NULL OR (type = 'INCOME' AND income_period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$')",
            name="ck_transactions_income_period_valid",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    type = Column(SAEnum(TransactionType, name="transaction_type_enum"), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    date = Column(Date, nullable=False, index=True)
    income_period = Column(String(7), nullable=True)
    description = Column(String(255), nullable=True)

    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    account_id = Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)

    # Double-entry link for transfers
    from_account_id = Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    to_account_id = Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)

    source = Column(String(50), default="MANUAL", nullable=False)  # MANUAL, GMAIL, CSV
    source_id = Column(String(255), nullable=True, index=True)    # Duplicate prevention for external sync
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    user = relationship("User", back_populates="transactions")
    category = relationship("Category", back_populates="transactions")
    account = relationship("Account", foreign_keys=[account_id], back_populates="transactions")
    from_account = relationship("Account", foreign_keys=[from_account_id])
    to_account = relationship("Account", foreign_keys=[to_account_id])


class Budget(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("user_id", "category_id", "month", name="uq_budgets_user_category_month"),
        CheckConstraint("is_enabled OR NOT rollover_enabled", name="ck_budgets_disabled_no_rollover"),
        CheckConstraint("limit_amount > 0 AND limit_amount <= 999999999999.99", name="ck_budgets_positive_base"),
        CheckConstraint("month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' AND month NOT LIKE '0000-%'", name="ck_budgets_month_valid"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False)
    month = Column(String(7), nullable=False)  # Format: YYYY-MM
    limit_amount = Column(Numeric(14, 2), nullable=False)
    is_enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    rollover_enabled = Column(Boolean, nullable=False, default=False, server_default=text("false"))

    user = relationship("User", back_populates="budgets")
    category = relationship("Category")


class BudgetPolicyMetadata(Base):
    __tablename__ = "budget_policy_metadata"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_budget_policy_metadata_singleton"),
        CheckConstraint("activation_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' AND activation_month NOT LIKE '0000-%'", name="ck_budget_policy_activation_valid"),
    )
    id = Column(Integer, primary_key=True, autoincrement=False)
    activation_month = Column(String(7), nullable=False)


class FinancialGoal(Base):
    __tablename__ = "financial_goals"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    target_amount = Column(Numeric(14, 2), nullable=False)
    saved_amount = Column(Numeric(14, 2), default=0.00, nullable=False)
    target_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # PH2.2: Archive a reconciled goal without deleting history.
    closed_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="goals")
    contributions = relationship("GoalContribution", back_populates="goal", cascade="all, delete-orphan")

class GoalContribution(Base):
    __tablename__ = "goal_contributions"

    __table_args__ = (
        UniqueConstraint(
            "transaction_id",
            name="uq_goal_contributions_transaction_id",
        ),
        UniqueConstraint(
            "reversal_transaction_id",
            name="uq_goal_contributions_reversal_transaction_id",
        ),
    )
    id = Column(Integer, primary_key=True, index=True)

    goal_id = Column(
        Integer,
        ForeignKey("financial_goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    account_id = Column(
        Integer,
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False
    )

    transaction_id = Column(
        Integer,
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=True
    )

    # PH2.2: Link to the compensating transfer.
    # NULL indicates the contribution has not been reversed.
    reversal_transaction_id = Column(
        Integer,
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=True,
    )

    reversed_at = Column(DateTime, nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    date = Column(Date, nullable=False)
    note = Column(String(255), nullable=True)

    goal = relationship(
        "FinancialGoal",
        back_populates="contributions"
    )

    account = relationship("Account")

    transaction = relationship(
        "Transaction",
        foreign_keys=[transaction_id]
    )
    reversal_transaction = relationship(
        "Transaction",
        foreign_keys=[reversal_transaction_id],
    )

# Add Frequency Enum
class RecurringFrequency(str, enum.Enum):
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"
    YEARLY = "YEARLY"
    
    # Also support lowercase lookups so legacy DB rows and raw forms don't crash
    weekly = "WEEKLY"
    monthly = "MONTHLY"
    yearly = "YEARLY"

    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            val_upper = value.upper()
            for member in cls:
                if member.value == val_upper or member.name == val_upper:
                    return member
        return super()._missing_(value)


# Add RecurringTransaction Model
class RecurringTransaction(Base):
    __tablename__ = "recurring_transactions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    description = Column(String(255), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    type = Column(SAEnum(TransactionType, name="transactiontype", native_enum=False), nullable=False)
    account_id = Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    to_account_id = Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True)
    frequency = Column(
        SAEnum(RecurringFrequency, values_callable=lambda x: [e.value for e in x], name="recurringfrequency", native_enum=False),
        nullable=False
    )
    next_date = Column(Date, nullable=False, index=True)
    created_at = Column(
        DateTime, 
        nullable=False, 
        default=datetime.utcnow,           # Used by SQLAlchemy if omitted
        server_default=func.now()          # Generates DEFAULT CURRENT_TIMESTAMP in DB
    )

    user = relationship("User", back_populates="recurring_transactions")
    account = relationship("Account", foreign_keys=[account_id], back_populates="recurring_transactions")
    to_account = relationship("Account", foreign_keys=[to_account_id])
    category = relationship("Category")


class IgnoredSourceId(Base):
    """Gmail message ids the user deleted from the ledger. Imports skip these forever,
    so a transaction that is still in the mailbox is not fetched or saved again."""
    __tablename__ = "ignored_source_ids"
    __table_args__ = (
        UniqueConstraint("user_id", "source_id", name="uq_ignored_source_ids_user_source"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
