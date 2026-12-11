import logging
from typing import List

import sqlglot
from sqlglot import exp

logger = logging.getLogger("nlsql.sql_validator")

# Set of prohibited expression classes – anything that mutates data or schema.
PROHIBITED = {
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Grant,
    exp.Revoke,
    exp.Execute,
}

# Additional prohibited keywords checked via string matching (for statements
# that sqlglot may parse as Command rather than a dedicated class).
_PROHIBITED_KEYWORDS = {"TRUNCATE", "CALL"}

def _is_prohibited(stmt: exp.Expression) -> bool:
    """Return ``True`` if *stmt* is an instance of a prohibited expression type."""
    if any(isinstance(stmt, p) for p in PROHIBITED):
        return True
    # sqlglot may parse some statements as Command; check the keyword.
    if isinstance(stmt, exp.Command):
        cmd = (stmt.this or "").upper().strip()
        if cmd in _PROHIBITED_KEYWORDS:
            return True
    return False

def validate_sql(sql: str, dialect: str = "mysql") -> str:
    """Validate that *sql* is a safe, read‑only statement for the given *dialect*.

    Returns the (potentially rewritten) SQL string. Raises ``ValueError`` when the
    query is empty, contains prohibited statements, cannot be parsed, or includes
    multiple statements.
    """
    sql = sql.strip()
    if not sql:
        raise ValueError("SQL query is empty.")

    try:
        parsed = sqlglot.parse_one(sql, read=dialect)
    except sqlglot.errors.ParseError as exc:
        logger.warning("SQL parsing failed for dialect %s: %s", dialect, exc)
        raise ValueError(f"Unable to parse SQL for dialect '{dialect}': {exc}")

    # Reject multiple statements (sqlglot represents them as a Union or similar).
    if isinstance(parsed, exp.Union) or (hasattr(parsed, "expressions") and len(parsed.expressions) > 1):
        raise ValueError("Multiple SQL statements are not allowed.")

    # Disallow destructive statements.
    if _is_prohibited(parsed):
        raise ValueError("Destructive or unsupported SQL statements are not allowed.")

    # Allow read‑only statements: SELECT, SHOW, and Command (for DESC/EXPLAIN/DESCRIBE).
    if isinstance(parsed, (exp.Select, exp.Show, exp.Command)):
        pass  # allowed
    else:
        raise ValueError("Only SELECT/SHOW/DESC/EXPLAIN queries are permitted.")

    # Enforce default LIMIT=200 for SELECT without LIMIT.
    if isinstance(parsed, exp.Select) and not parsed.args.get("limit"):
        parsed = parsed.copy()
        parsed.set("limit", exp.Limit(this=exp.Literal.number(200)))
        sql = parsed.sql(dialect=dialect)
        logger.info("Applied default LIMIT 200 to query.")

    return sql
