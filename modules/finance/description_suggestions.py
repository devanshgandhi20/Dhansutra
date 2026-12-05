"""PH2.7A: bounded, read-only description suggestions for an authenticated owner.

No application/config imports here; the caller supplies the existing Transaction table.
"""
from sqlalchemy import case, func, literal, select

# Python/JavaScript common whitespace plus the additional Python whitespace characters.
TRIM_CHARS = " \t\n\r\v\f\x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


def escape_like(value: str) -> str:
    return value.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def description_statement(table, user_id: int, query: str, limit: int, *, dialect: str):
    """One SELECT; no date/source cutoff or transaction rows returned to the client."""
    if dialect not in ("postgresql", "sqlite"):
        raise ValueError("Unsupported description search dialect")
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("Invalid owner")
    if not isinstance(query, str) or len(query) > 255 or "\x00" in query:
        raise ValueError("Invalid search")
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Invalid suggestion limit")
    q = query.strip(TRIM_CHARS)
    c = table.c
    # PostgreSQL btrim accepts an explicit character set; SQLite trim is equivalent
    # for the isolated tests. Case conversion follows the database's collation.
    trimmed = (func.btrim if dialect == "postgresql" else func.trim)(c.description, TRIM_CHARS)
    key = func.lower(trimmed)
    filters = [c.user_id == user_id, c.description.is_not(None), trimmed != ""]
    rank = literal(0)
    if len(q) == 1:
        filters.append(literal(False))
    elif q:
        escaped = escape_like(q)
        prefix = key.like(func.lower(literal(escaped + "%")), escape="!")
        contains = key.like(func.lower(literal("%" + escaped + "%")), escape="!")
        filters.append(contains)
        rank = case((key == func.lower(literal(q)), 0), (prefix, 1), else_=2)
    else:
        limit = min(limit, 8)
    latest = (c.date.desc(), c.created_at.desc(), c.id.desc())
    rows = select(
        trimmed.label("description"), key.label("normalized"), rank.label("match_rank"),
        func.count().over(partition_by=key).label("frequency"),
        func.row_number().over(partition_by=key, order_by=latest).label("choice"),
        c.date.label("last_date"), c.created_at.label("last_created"), c.id.label("last_id"),
    ).where(*filters).subquery()
    return (select(rows.c.description).where(rows.c.choice == 1)
            .order_by(rows.c.match_rank, rows.c.frequency.desc(), rows.c.last_date.desc(),
                      rows.c.last_created.desc(), rows.c.last_id.desc(), rows.c.normalized)
            .limit(limit))


def find_description_suggestions(db, table, user_id: int, query: str, limit: int = 10) -> list[str]:
    stmt = description_statement(table, user_id, query, limit, dialect=db.get_bind().dialect.name)
    # Never autoflush unrelated pending ORM changes while reading suggestions.
    with db.no_autoflush:
        return list(db.execute(stmt).scalars().all())
