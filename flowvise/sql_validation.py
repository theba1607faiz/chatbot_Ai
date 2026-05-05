"""
SQL validation and result grounding for Flowvise.

The validator is intentionally conservative. It is not a full SQL parser, but it
blocks unsafe statements, unknown tables, and clear top-level column mistakes
before the database executes generated SQL.
"""
from __future__ import annotations

import re
from typing import Any, Optional

try:
    from business_definitions import SAFE_TABLES, get_safe_columns
except ImportError:
    SAFE_TABLES = {}

    def get_safe_columns(table_name: str) -> list[str] | None:
        return None


FORBIDDEN_KEYWORDS = {
    "DROP",
    "TRUNCATE",
    "DELETE",
    "INSERT",
    "UPDATE",
    "ALTER",
    "CREATE",
    "GRANT",
    "REVOKE",
    "COPY",
    "CALL",
    "DO",
    "EXECUTE",
    "MERGE",
    "VACUUM",
    "ANALYZE",
}
FORBIDDEN_FUNCTIONS = {"pg_sleep", "dblink", "lo_import", "lo_export"}
ALLOWED_QUERY_TYPES = {"SELECT", "WITH"}
DEFAULT_TOP_LEVEL_COLUMNS = {"id", "document", "updated_at"}


def _strip_sql_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql or "", flags=re.DOTALL)
    sql = re.sub(r"--[^\n\r]*", " ", sql)
    return sql.strip()


def _normalize_identifier(identifier: str) -> str:
    return identifier.strip().strip('"').split(".")[-1].strip('"').lower()


def _split_statements(sql: str) -> list[str]:
    clean = _strip_sql_comments(sql)
    parts = [part.strip() for part in clean.split(";") if part.strip()]
    return parts


def validate_sql_syntax(sql: str) -> tuple[bool, Optional[str]]:
    """Validate query shape and dangerous tokens."""
    statements = _split_statements(sql)
    if len(statements) != 1:
        return False, "Exactly one SELECT statement is allowed."
    if not statements:
        return False, "SQL is empty."

    statement = statements[0]
    sql_upper = statement.upper()
    if not any(sql_upper.startswith(query_type) for query_type in ALLOWED_QUERY_TYPES):
        return False, "Only SELECT and WITH statements are allowed."

    for keyword in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{re.escape(keyword)}\b", sql_upper):
            return False, f"Forbidden keyword '{keyword}' detected. Only read-only SELECT queries are allowed."

    lowered = statement.lower()
    for fn in FORBIDDEN_FUNCTIONS:
        if re.search(rf"\b{re.escape(fn)}\s*\(", lowered):
            return False, f"Forbidden function '{fn}' detected."

    if re.search(r"\b(your_table_name|example_table|table_name|column_name)\b", lowered):
        return False, "SQL contains placeholder identifiers instead of real schema names."

    return True, None


def extract_cte_names(sql: str) -> set[str]:
    """Extract simple CTE names from a WITH clause."""
    clean = _strip_sql_comments(sql)
    if not clean.upper().startswith("WITH"):
        return set()
    names: set[str] = set()
    for match in re.finditer(r"(?:WITH|,)\s+([A-Za-z_][\w]*)\s+AS\s*\(", clean, re.IGNORECASE):
        names.add(match.group(1).lower())
    return names


def extract_table_aliases(sql: str) -> dict[str, str]:
    """
    Return alias/name -> base table name from FROM/JOIN clauses.

    Example: FROM public.deals d -> {"d": "deals", "deals": "deals"}.
    """
    clean = _strip_sql_comments(sql)
    aliases: dict[str, str] = {}
    cte_names = extract_cte_names(clean)
    pattern = re.compile(
        r"\b(?:FROM|JOIN)\s+((?:\"?[A-Za-z_][\w]*\"?\.)?\"?[A-Za-z_][\w]*\"?)"
        r"(?:\s+(?:AS\s+)?(?!ON\b|WHERE\b|JOIN\b|LEFT\b|RIGHT\b|INNER\b|OUTER\b|FULL\b|CROSS\b|GROUP\b|ORDER\b|LIMIT\b)([A-Za-z_][\w]*))?",
        re.IGNORECASE,
    )
    stop_aliases = {"on", "where", "join", "left", "right", "inner", "outer", "full", "cross", "group", "order", "limit"}
    for table_ref, alias in pattern.findall(clean):
        table_name = _normalize_identifier(table_ref)
        if table_name in cte_names:
            continue
        aliases[table_name] = table_name
        if alias and alias.lower() not in stop_aliases:
            aliases[alias.lower()] = table_name
    return aliases


def extract_referenced_tables(sql: str) -> set[str]:
    """Extract base table names referenced in FROM/JOIN clauses."""
    return set(extract_table_aliases(sql).values())


def _default_known_tables() -> set[str]:
    return set(SAFE_TABLES) or {
        "companies",
        "contacts",
        "deals",
        "invoices",
        "sales",
        "createtasks",
        "targets",
        "outreaches",
        "meetings",
        "products",
        "publicleads",
        "departments",
        "technologies",
        "sources",
    }


def validate_tables_exist(sql: str, known_tables: set[str] | None = None) -> tuple[bool, Optional[str]]:
    """Check referenced tables against authoritative schema names."""
    known = {_normalize_identifier(table) for table in (known_tables or _default_known_tables())}
    referenced = extract_referenced_tables(sql)
    unknown = referenced - known
    if unknown:
        known_preview = ", ".join(sorted(known)[:30])
        return False, f"Unknown table(s): {', '.join(sorted(unknown))}. Known tables include: {known_preview}"
    return True, None


def validate_columns_exist(
    sql: str,
    known_columns: dict[str, set[str]] | None = None,
) -> tuple[bool, Optional[str]]:
    """
    Validate qualified top-level column references where possible.

    JSON document fields such as document->>'companyName' are not top-level
    columns, so this only validates alias.column or table.column references.
    """
    aliases = extract_table_aliases(sql)
    if not aliases:
        return True, None

    for qualifier, column in re.findall(r"\b([A-Za-z_][\w]*)\.([A-Za-z_][\w]*)\b", _strip_sql_comments(sql)):
        q = qualifier.lower()
        col = column.lower()
        if q not in aliases:
            continue
        table = aliases[q]
        if known_columns and table in known_columns:
            allowed = {c.lower() for c in known_columns[table]}
        else:
            safe_columns = get_safe_columns(table)
            allowed = {c.lower() for c in (safe_columns or DEFAULT_TOP_LEVEL_COLUMNS)}
        if col not in allowed:
            return False, f"Unknown top-level column '{column}' on table '{table}'. Use document->>'fieldName' for JSONB business fields."
    return True, None


def validate_sql_safety(
    sql: str,
    known_tables: set[str] | None = None,
    known_columns: dict[str, set[str]] | None = None,
) -> tuple[bool, Optional[str]]:
    """Run all SQL safety checks."""
    is_valid, error = validate_sql_syntax(sql)
    if not is_valid:
        return False, error

    tables_ok, error = validate_tables_exist(sql, known_tables)
    if not tables_ok:
        return False, error

    columns_ok, error = validate_columns_exist(sql, known_columns)
    if not columns_ok:
        return False, error

    return True, None


def build_explain_sql(sql: str) -> str:
    """Return a safe EXPLAIN wrapper for a validated SELECT statement."""
    statement = _split_statements(sql)[0]
    return f"EXPLAIN {statement}"


def ground_answer_in_result(user_question: str, sql_query: str, result_df: Any) -> tuple[bool, str]:
    """Determine if a query result can support a factual answer."""
    import pandas as pd

    if result_df is None:
        return False, "The SQL query did not return a result set, so I cannot answer from database data."
    if isinstance(result_df, pd.DataFrame) and len(result_df) == 0:
        return False, "I could not find matching data for that request."
    if isinstance(result_df, pd.DataFrame):
        return True, f"Query returned {len(result_df)} row(s) with {len(result_df.columns)} column(s)."
    return True, "Query executed and returned data."


def format_result_summary(result_df: Any, max_rows: int = 5) -> str:
    """Create a brief factual summary derived only from returned rows."""
    import pandas as pd

    if result_df is None:
        return "The query did not return data."
    if isinstance(result_df, pd.DataFrame):
        if result_df.empty:
            return "I could not find matching data."
        cols = ", ".join(str(c) for c in result_df.columns.tolist())
        if len(result_df) == 1:
            row = result_df.iloc[0].to_dict()
            preview = ", ".join(f"{k}={row[k]}" for k in list(row.keys())[:6])
            return f"Found 1 matching row. {preview}"
        return f"Found {len(result_df)} matching rows. Columns: {cols}"
    return "The query executed and returned data."


def should_refuse_answer(
    user_question: str,
    sql_result: Any,
    sql_error: Optional[str] = None,
) -> tuple[bool, Optional[str]]:
    """Return whether the final answer should be refused."""
    if sql_error:
        return True, f"SQL execution failed: {sql_error}. I cannot answer without executed SQL results."

    import pandas as pd

    if sql_result is None or (isinstance(sql_result, pd.DataFrame) and len(sql_result) == 0):
        return True, "I could not find matching data in the database."
    return False, None


AMBIGUOUS_KEYWORDS = {
    "best": "Do you mean best by revenue, deal count, or recency?",
    "top": "Do you mean top by count, revenue, quantity, or recent activity?",
    "high": "High by which metric?",
    "high performing": "High performing by revenue, deal count, win rate, or target achievement?",
    "active": "Active by which signal: recent deals, recent invoices, won leads, or open tasks?",
    "recent": "What timeframe should I use?",
    "growth": "Growth of which metric and compared to which period?",
    "performance": "Which performance metric interests you: revenue, deal count, win rate, or target achievement?",
}


def detect_ambiguity(question: str) -> Optional[str]:
    """Detect a simple ambiguous term. Prefer business_definitions in runtime."""
    q_lower = " ".join((question or "").lower().split())
    for term in sorted(AMBIGUOUS_KEYWORDS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(term)}\b", q_lower):
            return term
    return None


def build_clarification_prompt(ambiguous_term: str) -> Optional[str]:
    """Build a clarification question for a simple ambiguous term."""
    return AMBIGUOUS_KEYWORDS.get(ambiguous_term)
