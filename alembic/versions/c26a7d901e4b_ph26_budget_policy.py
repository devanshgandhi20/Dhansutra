"""PH2.6 additive effective-dated budget policy.

Revision ID: c26a7d901e4b
Revises: b4f8c2a7d910
"""
from alembic import op
import sqlalchemy as sa

revision = 'c26a7d901e4b'
down_revision = 'b4f8c2a7d910'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != 'postgresql':
        raise RuntimeError('PH2.6 migration requires online PostgreSQL verification')
    # Release gate must quiesce old writers. Lock the three relevant relations
    # through validation and transactional DDL; do not repair legacy rows.
    conn.execute(sa.text("SET LOCAL lock_timeout = '10s'"))
    conn.execute(sa.text('LOCK TABLE users, categories, budgets IN ACCESS EXCLUSIVE MODE'))
    invalid = conn.execute(sa.text("""
        SELECT count(*) FROM budgets b
        LEFT JOIN users u ON u.id = b.user_id
        LEFT JOIN categories c ON c.id = b.category_id
        WHERE u.id IS NULL OR c.id IS NULL
          OR NOT (c.is_system IS TRUE OR c.user_id IS NOT DISTINCT FROM b.user_id)
          OR c.type::text IS DISTINCT FROM 'EXPENSE'
          OR b.month IS NULL OR b.month !~ '^[0-9]{4}-(0[1-9]|1[0-2])$'
          OR left(b.month, 4) = '0000'
          OR b.limit_amount IS NULL OR b.limit_amount <= 0
          OR b.limit_amount::text IN ('NaN', 'Infinity', '-Infinity')
    """)).scalar_one()
    duplicates = conn.execute(sa.text("""
        SELECT count(*) FROM (
          SELECT user_id, category_id, month FROM budgets
          GROUP BY user_id, category_id, month HAVING count(*) > 1
        ) d
    """)).scalar_one()
    if invalid or duplicates:
        raise RuntimeError('PH2.6 legacy budget validation failed; no automatic repair')
    op.add_column('budgets', sa.Column('is_enabled', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column('budgets', sa.Column('rollover_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
    # Disabled events retain the last positive stored base for provenance;
    # their effective allowance is zero. Existing positive-amount rules survive.
    op.create_check_constraint('ck_budgets_disabled_no_rollover', 'budgets', 'is_enabled OR NOT rollover_enabled')
    op.create_check_constraint('ck_budgets_positive_base', 'budgets', 'limit_amount > 0 AND limit_amount <= 999999999999.99')
    op.create_check_constraint('ck_budgets_month_valid', 'budgets', "month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' AND month NOT LIKE '0000-%'")
    op.add_column('users', sa.Column('budget_policy_revision', sa.BigInteger(), nullable=False, server_default=sa.text('0')))
    op.create_table('budget_policy_metadata',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column('activation_month', sa.String(7), nullable=False),
        sa.CheckConstraint('id = 1', name='ck_budget_policy_metadata_singleton'),
        sa.CheckConstraint("activation_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' AND activation_month NOT LIKE '0000-%'", name='ck_budget_policy_activation_valid'))
    conn.execute(sa.text("""
        INSERT INTO budget_policy_metadata (id, activation_month)
        VALUES (1, to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM'))
    """))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name != 'postgresql':
        raise RuntimeError('PH2.6 downgrade requires online PostgreSQL')
    conn.execute(sa.text("SET LOCAL lock_timeout = '10s'"))
    conn.execute(sa.text('LOCK TABLE users, budgets, budget_policy_metadata IN ACCESS EXCLUSIVE MODE'))
    used = conn.execute(sa.text("""
        SELECT EXISTS (SELECT 1 FROM users WHERE budget_policy_revision <> 0)
            OR EXISTS (SELECT 1 FROM budgets WHERE NOT is_enabled OR rollover_enabled)
    """)).scalar_one()
    if used:
        raise RuntimeError('PH2.6 policy used; destructive semantic downgrade blocked; reconcile using recovery plan')
    op.drop_table('budget_policy_metadata')
    op.drop_column('users', 'budget_policy_revision')
    op.drop_constraint('ck_budgets_month_valid', 'budgets', type_='check')
    op.drop_constraint('ck_budgets_positive_base', 'budgets', type_='check')
    op.drop_constraint('ck_budgets_disabled_no_rollover', 'budgets', type_='check')
    op.drop_column('budgets', 'rollover_enabled')
    op.drop_column('budgets', 'is_enabled')
