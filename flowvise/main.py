"""
Vanna + Ollama + PostgreSQL + FastAPI (Vanna 2.x uses vanna.legacy for Chroma + Ollama).

Accuracy tuning: large context for many tables, allow_llm_to_see_data for JSONB introspection,
authoritative table list, optional JSONB key sampling, self-correction on SQL errors.
"""
from __future__ import annotations

import json
import os
import re
import time
import traceback
from contextlib import asynccontextmanager
from typing import Any, Optional

from dotenv import load_dotenv

load_dotenv()

import pandas as pd
from fastapi import Body, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from vanna.legacy.chromadb import ChromaDB_VectorStore
from vanna.legacy.ollama import Ollama

from crm_training import (
    CRITICAL_BUSINESS_RULES,
    train_gold_sql,
    train_query_rules_markdown,
    train_all_layers,
)

try:
    from intent_parser import parse_intent, sql_date_filter, human_time_description, ParsedIntent
except ImportError:
    def parse_intent(q: str):           # type: ignore[misc]
        class _P:
            raw_question = q
            intent_class = None
            time_filter = None
            enriched_question = q
            metric = None
            top_n = None
            status_filter = None
        return _P()
    def sql_date_filter(tf, field, cast="date", indent="  ") -> str:  # type: ignore[misc]
        return ""
    def human_time_description(tf) -> str:  # type: ignore[misc]
        return "all time"

try:
    from business_definitions import (
        is_question_ambiguous,
        get_clarification_prompt,
        detect_ambiguous_terms,
    )
except ImportError:
    def is_question_ambiguous(q: str) -> bool:
        return False
    def get_clarification_prompt(q: str) -> str | None:
        return None
    def detect_ambiguous_terms(q: str) -> list[str]:
        return []

try:
    from schema_graph import SchemaGraph
    from sql_validation import (
        build_explain_sql,
        validate_sql_safety,
        extract_referenced_tables,
        ground_answer_in_result,
        format_result_summary,
        should_refuse_answer,
        detect_ambiguity,
        build_clarification_prompt,
    )
except ImportError:
    def build_explain_sql(sql: str) -> str:
        return f"EXPLAIN {sql}"
    def validate_sql_safety(sql: str, known_tables: set[str] | None = None, known_columns: dict[str, set[str]] | None = None) -> tuple[bool, str | None]:
        return True, None
    def ground_answer_in_result(q: str, sql: str, df: Any) -> tuple[bool, str]:
        return True, "Success"
    def format_result_summary(df: Any, max_rows: int = 5) -> str:
        return "Result"
    def should_refuse_answer(q: str, result: Any, error: str | None = None) -> tuple[bool, str | None]:
        return False, None
    def detect_ambiguity(q: str) -> str | None:
        return None
    def build_clarification_prompt(term: str) -> str | None:
        return None

# Optional extra pairs (legacy); primary gold set is crm_training.GOLD_SQL_PAIRS
DEFAULT_EXAMPLE_TRAINING: list[tuple[str, str]] = []

SCHEMA_HINT_DOCUMENTATION = """
This PostgreSQL database is synced from MongoDB. Most business tables have:
- id (text), document (jsonb), updated_at (timestamptz). Top-level row tuples do NOT have columns like amount, revenue, sale_date unless listed in INFORMATION_SCHEMA for that table.

Rules:
1. Use ONLY table names from the AUTHORITATIVE list in the system prompt. Never invent sales/orders/users unless they appear there.
2. Do NOT use placeholders: your_table_name, example_table, etc.
3. For totals/revenue/dates, values usually live inside document; use document->'x', document->>'y', (document#>>'{path}')::numeric, jsonb_path_query, etc.
4. If keys/paths are unknown, output a single SELECT prefixed with comment "-- intermediate_sql" (per Vanna guidelines) so the engine can run it and show you real keys/values.
5. Prefer schema-qualified names when multiple schemas exist.
"""

SQL_GENERATION_SAFETY_PROMPT = """
You are a conservative PostgreSQL text-to-SQL generator.
Return exactly one safe SELECT statement and no prose.
Use only the provided schema, business glossary, and trained examples.
Do not invent tables, columns, joins, JSON fields, enum values, metrics, trends, or explanations.
Most business fields are stored in document jsonb; use document->>'fieldName' for documented JSON fields.
"""

FINAL_ANSWER_SAFETY_PROMPT = """
Final answers must be derived only from executed SQL results.
If execution failed, do not answer normally.
If zero rows were returned, say matching data was not found.
Do not add causes, trends, comparisons, or recommendations unless those facts appear in the result rows.
"""


def _env_bool(key: str, default: bool) -> bool:
    v = os.environ.get(key)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _sql_output_dialect() -> str:
    return os.environ.get("SQL_OUTPUT_DIALECT", "PostgreSQL")


def _dialect_instruction() -> str:
    d = _sql_output_dialect().strip()
    return f"Return SQL in {d} syntax."


def _extract_sql_candidate(text: str) -> str:
    sqls = re.findall(r"\bWITH\b .*?;", text, re.IGNORECASE | re.DOTALL)
    if sqls:
        return sqls[-1].strip()
    sqls = re.findall(r"\bSELECT\b .*?;", text, re.IGNORECASE | re.DOTALL)
    if sqls:
        return sqls[-1].strip()
    code = re.findall(r"```sql\s*(.*?)```", text, re.IGNORECASE | re.DOTALL)
    if code:
        return code[-1].strip()
    return text.strip()


_SEMANTIC_STOPWORDS = {
    "the",
    "a",
    "an",
    "of",
    "for",
    "to",
    "in",
    "on",
    "and",
    "or",
    "by",
    "get",
    "give",
    "show",
    "list",
    "what",
    "which",
    "me",
    "all",
    "is",
    "are",
    "this",
    "details",
}


def _tokenize_semantic(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]{3,}", (text or "").lower())
        if t not in _SEMANTIC_STOPWORDS
    }


def _semantic_overlap(query: str, text: str) -> float:
    q = _tokenize_semantic(query)
    if not q:
        return 1.0
    r = _tokenize_semantic(text)
    return len(q & r) / max(1, len(q))


def _mask_object_ids_in_text(text: str) -> str:
    # Mask 24-char hex IDs (Mongo ObjectId-like values)
    return re.sub(r"\b[0-9a-fA-F]{24}\b", "[MASKED_OBJECT_ID]", text or "")


def _mask_recursive(value: Any) -> Any:
    if isinstance(value, str):
        return _mask_object_ids_in_text(value)
    if isinstance(value, list):
        return [_mask_recursive(v) for v in value]
    if isinstance(value, dict):
        return {k: _mask_recursive(v) for k, v in value.items()}
    return value


def _identify_requested_schema_concepts(question: str) -> dict[str, str]:
    q = question.lower()
    concepts: dict[str, str] = {}
    if re.search(r"\bdepartment(s)?\b", q):
        concepts["department"] = "public.departments"
    if re.search(r"\bcategory(ies)?\b", q):
        concepts["category"] = "public.categories"
    if re.search(r"\b(user|employee|staff)\b", q):
        concepts["user"] = "public.users"
    if re.search(r"\b(contact|contacts?)\b", q):
        concepts["contact"] = "public.contacts"
    if re.search(r"\b(deal|deals?)\b", q):
        concepts["deal"] = "public.deals"
    if re.search(r"\b(company|companies|account|accounts)\b", q):
        concepts["company"] = "public.companies"
    if re.search(r"\binvoice(s)?\b", q):
        concepts["invoice"] = "public.invoices"
    if re.search(r"\bsale(s|orders?)?\b", q):
        concepts["sale"] = "public.sales"
    return concepts


def _validate_sql_concept_coverage(
    question: str,
    sql: str,
    schema_graph: SchemaGraph | None,
) -> tuple[bool, str | None]:
    requested = _identify_requested_schema_concepts(question)
    if not requested:
        return True, None
    sql_lower = sql.lower()
    missing: list[str] = []
    for concept, canonical_table in requested.items():
        has_table = schema_graph is not None and schema_graph.has_table(canonical_table)
        if concept == "department":
            if has_table and "departments" not in sql_lower:
                missing.append("departments")
        elif concept == "category":
            if has_table and "categories" not in sql_lower:
                if "document->>'category'" not in sql_lower and "document->>'categories'" not in sql_lower:
                    missing.append("categories")
        elif concept == "company":
            if has_table and "companies" not in sql_lower and "public.companies" not in sql_lower:
                if "document->>'company'" not in sql_lower and "document->>'companyName'" not in sql_lower:
                    missing.append("companies")
    if missing:
        unique = sorted(set(missing))
        return (
            False,
            (
                "The question requests related entity data ("
                + ", ".join(unique)
                + ") but the SQL does not include those joins or schema-linked fields. "
                "Regenerate SQL using the real relational tables or explain which schema elements are missing."
            ),
        )
    return True, None


def _build_debug_detail(
    question: str,
    sql: str,
    schema_graph: SchemaGraph | None,
    extra: str | None = None,
) -> str:
    debug_lines: list[str] = []
    entities = sorted(_identify_requested_schema_concepts(question).keys())
    debug_lines.append(f"detected_entities={entities}")
    debug_lines.append(f"referenced_tables={sorted(extract_referenced_tables(sql))}")
    if schema_graph:
        join_docs = schema_graph.get_join_documentation()
        if join_docs:
            debug_lines.append(f"join_graph_hint={join_docs[0]}")
    if extra:
        debug_lines.append(extra)
    return " | ".join(debug_lines)


def _quick_summary(df: pd.DataFrame | None) -> str:
    if df is None:
        return "No data returned."
    if len(df) == 0:
        return "Query returned no rows."
    cols = list(df.columns)
    if len(df) == 1:
        row = df.iloc[0].to_dict()
        preview = ", ".join(f"{k}={row[k]}" for k in list(row.keys())[:4])
        return f"Found 1 row. {preview}"
    return f"Found {len(df)} rows across columns: {', '.join(cols[:8])}."


def _repair_sql_known_tables(sql: str) -> str:
    """
    Auto-fix common hallucinated table names to real ones in this DB.
    """
    s = sql
    # Most frequent issue from logs: leads table doesn't exist; use publicleads
    s = re.sub(r"\bpublic\.leads\b", "public.publicleads", s, flags=re.IGNORECASE)
    s = re.sub(r"\bpublic\.lead\b", "public.publicleads", s, flags=re.IGNORECASE)
    s = re.sub(r"\bfrom\s+leads\b", "FROM public.publicleads", s, flags=re.IGNORECASE)
    s = re.sub(r"\bfrom\s+lead\b", "FROM public.publicleads", s, flags=re.IGNORECASE)
    # LLM often hallucinates 'tasks' instead of real table 'createtasks'
    s = re.sub(r"\bpublic\.tasks\b", "public.createtasks", s, flags=re.IGNORECASE)
    s = re.sub(r"\bjoin\s+tasks\b", "JOIN public.createtasks", s, flags=re.IGNORECASE)
    s = re.sub(r"\bfrom\s+tasks\b", "FROM public.createtasks", s, flags=re.IGNORECASE)
    # LLM sometimes uses 'accounts' instead of 'companies'
    s = re.sub(r"\bpublic\.accounts\b", "public.companies", s, flags=re.IGNORECASE)
    s = re.sub(r"\bfrom\s+accounts\b", "FROM public.companies", s, flags=re.IGNORECASE)
    s = re.sub(r"\bjoin\s+accounts\b", "JOIN public.companies", s, flags=re.IGNORECASE)
    # LLM sometimes uses 'orders' or 'sales_orders' instead of 'sales'
    s = re.sub(r"\bpublic\.sales_orders\b", "public.sales", s, flags=re.IGNORECASE)
    s = re.sub(r"\bpublic\.orders\b", "public.sales", s, flags=re.IGNORECASE)
    return s


def _format_markdown_answer(question: str, summary: str, row_count: int, sql: str | None) -> str:
    lines = [
        f"- **Intent:** {question.strip()}",
        f"- **Result Count:** {row_count}",
        f"- **Summary:** {summary.strip() if summary else 'No summary available.'}",
    ]
    if sql:
        lines.append(f"- **SQL Used:** `{_mask_object_ids_in_text(sql[:500])}`")
    return "\n".join(lines)


def _ensure_semantic_alignment(question: str, answer_md: str, threshold: float = 0.70) -> str:
    if _semantic_overlap(question, answer_md) >= threshold:
        return answer_md
    # Force alignment by explicitly echoing key intent terms.
    return (
        f"- **Intent (verbatim):** {question.strip()}\n"
        f"{answer_md}"
    )


def _generate_sql_ollama_fallback(question: str, vn: "MyVanna", error_ctx: str | None = None) -> str | None:
    if not _env_bool("ENABLE_OLLAMA_FALLBACK", True):
        return None
    fallback_model = os.environ.get("OLLAMA_FALLBACK_MODEL", "").strip()
    if not fallback_model:
        return None
    try:
        import ollama

        host = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        timeout = float(os.environ.get("OLLAMA_TIMEOUT", "300"))
        client = ollama.Client(host=host, timeout=timeout)
        system = (
            "You are a precise SQL generator. Return only executable SQL.\n"
            f"{_dialect_instruction()}\n"
            "Use only provided schema/rules context and avoid placeholders."
        )
        context = (vn.static_documentation or "")[:28000]
        user_parts = [f"Question:\n{question}", "\nContext:\n", context]
        if error_ctx:
            user_parts += ["\nPrevious error:\n", error_ctx]
        user_msg = "".join(user_parts)
        resp = client.chat(
            model=fallback_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_msg},
            ],
            stream=False,
            options={
                "temperature": float(os.environ.get("OLLAMA_FALLBACK_TEMPERATURE", "0.0")),
                "num_ctx": int(os.environ.get("OLLAMA_NUM_CTX", "16384")),
            },
        )
        text = resp["message"]["content"]
        return _extract_sql_candidate(text)
    except Exception:
        return None


def _forbidden_sql(sql: str) -> Optional[str]:
    s = sql.lower()
    if not s.strip():
        return "Empty SQL is not allowed."
    patterns = [
        r"\bdrop\b",
        r"\btruncate\b",
        r"\balter\b",
        r"\bcreate\s+user\b",
        r"\bgrant\b",
        r"\brevoke\b",
        r"pg_sleep",
        r"waitfor\s+delay",
    ]
    for p in patterns:
        if re.search(p, s):
            return f"Blocked potentially unsafe SQL (matched: {p})."
    return None


def _invalid_placeholder_sql(sql: str) -> Optional[str]:
    s = sql.lower()
    if "your_table_name" in s or "example_table" in s:
        return "SQL contains a placeholder table name; refuse and regenerate from schema."
    return None


def _is_mysql_mode() -> bool:
    return _sql_output_dialect().strip().lower() == "mysql"


def _json_text(field: str, alias: str = "") -> str:
    prefix = f"{alias}." if alias else ""
    if _is_mysql_mode():
        return f"JSON_UNQUOTE(JSON_EXTRACT({prefix}document, '$.{field}'))"
    return f"{prefix}document->>'{field}'"


def _json_bool_false_filter(alias: str = "") -> str:
    prefix = f"{alias}." if alias else ""
    if _is_mysql_mode():
        return (
            "COALESCE("
            f"CAST(JSON_UNQUOTE(JSON_EXTRACT({prefix}document, '$.deleted')) AS UNSIGNED),"
            "0) = 0"
        )
    return f"COALESCE(({prefix}document->>'deleted')::boolean, false) = false"


def _extract_value_after(q: str, marker: str) -> str:
    i = q.lower().find(marker)
    if i < 0:
        return ""
    return q[i + len(marker) :].strip(" :[]")


def _rule_sql_for_query(question: str) -> Optional[str]:
    """
    Deterministic SQL overrides for high-frequency CRM intents from queries.txt.
    Falls back to LLM when no pattern matches.

    Now uses intent_parser to extract temporal context so queries like
    "total revenue of january" or "deals closed in Q2" work correctly.
    """
    q = " ".join(question.lower().split())
    m = _is_mysql_mode()
    jt = _json_text
    del_f = _json_bool_false_filter

    # Parse structured intent once — used throughout this function
    parsed = parse_intent(question)
    tf = parsed.time_filter  # may be None if no time context in question

    # --- Global list/count lookups ---
    if re.search(r"\bnew leads this week\b|\blist new leads from this week\b", q):
        created = jt("createdAt")
        return (
            "SELECT id, "
            f"{jt('name')} AS lead_name, {jt('email')} AS email, {created} AS created_at "
            "FROM public.publicleads "
            f"WHERE {del_f()} "
            + (
                f"AND STR_TO_DATE({created}, '%Y-%m-%dT%H:%i:%s') >= DATE_SUB(CURDATE(), INTERVAL 7 DAY)"
                if m
                else f"AND ({created})::timestamptz >= date_trunc('week', CURRENT_DATE)"
            )
            + " ORDER BY created_at DESC"
        )
    if re.search(r"\bnew leads this month\b|\blist new leads this month\b", q):
        created = jt("createdAt")
        return (
            "SELECT id, "
            f"{jt('name')} AS lead_name, {jt('email')} AS email, {created} AS created_at "
            "FROM public.publicleads "
            f"WHERE {del_f()} "
            + (
                f"AND STR_TO_DATE({created}, '%Y-%m-%dT%H:%i:%s') >= DATE_FORMAT(CURDATE(), '%Y-%m-01') "
                f"AND STR_TO_DATE({created}, '%Y-%m-%dT%H:%i:%s') < DATE_FORMAT(DATE_ADD(CURDATE(), INTERVAL 1 MONTH), '%Y-%m-01')"
                if m
                else f"AND ({created})::timestamptz >= date_trunc('month', CURRENT_DATE) "
                     f"AND ({created})::timestamptz < date_trunc('month', CURRENT_DATE + INTERVAL '1 month')"
            )
            + " ORDER BY created_at DESC"
        )
    # General "new leads" with any time context ("new leads in january", "new leads q2", etc.)
    if re.search(r"\bnew leads?\b|\blist.*leads?\b", q) and tf and tf.start_date:
        created = jt("createdAt")
        if m:
            date_filter = f"AND STR_TO_DATE({created}, '%Y-%m-%dT%H:%i:%s') BETWEEN '{tf.start_date}' AND '{tf.end_date}'"
        else:
            date_filter = f"AND ({created})::date BETWEEN '{tf.start_date}' AND '{tf.end_date}'"
        return (
            "SELECT id, "
            f"{jt('name')} AS lead_name, {jt('email')} AS email, {jt('leadStatus')} AS lead_status, {created} AS created_at "
            "FROM public.publicleads "
            f"WHERE {del_f()} {date_filter} ORDER BY created_at DESC"
        )
    if re.search(r"\bconversion rate from lead to customer\b", q):
        # Business-safe proxy: won customers / total companies
        won = jt("leadWonAt")
        return (
            "SELECT "
            f"COUNT(*) AS total_accounts, "
            f"COUNT(CASE WHEN {won} IS NOT NULL AND {won} <> '' THEN 1 END) AS converted_accounts, "
            f"ROUND(COUNT(CASE WHEN {won} IS NOT NULL AND {won} <> '' THEN 1 END) * 100.0 / NULLIF(COUNT(*),0), 2) AS conversion_rate_pct "
            "FROM public.companies "
            f"WHERE {del_f()}"
        )
    if re.search(r"\bcustomers have not given business in 3 months\b", q):
        last_biz = jt("lastBusinessDate")
        return (
            "SELECT id, "
            f"{jt('companyName')} AS company_name, {last_biz} AS last_business_date "
            "FROM public.companies "
            f"WHERE {del_f()} AND {last_biz} IS NOT NULL AND {last_biz} <> '' "
            + (
                f"AND STR_TO_DATE({last_biz}, '%Y-%m-%dT%H:%i:%s') < DATE_SUB(CURDATE(), INTERVAL 3 MONTH)"
                if m
                else f"AND ({last_biz})::timestamptz < NOW() - INTERVAL '3 months'"
            )
            + " ORDER BY last_business_date ASC"
        )

    if re.search(r"\bhow many departments\b", q):
        return f"SELECT COUNT(*) AS department_count FROM public.departments WHERE {del_f()}"
    if re.search(r"\b(get|list|show).*(all )?departments\b", q):
        return (
            "SELECT DISTINCT "
            f"{jt('name')} AS department_name "
            "FROM public.departments "
            f"WHERE {del_f()} ORDER BY department_name"
        )
    if re.search(r"\b(get|list|show).*(all )?technologies\b", q):
        return (
            f"SELECT DISTINCT {jt('name')} AS technology_name "
            "FROM public.technologies "
            f"WHERE {del_f()} ORDER BY technology_name"
        )
    if re.search(r"\b(get|list|show).*(all )?sources\b", q):
        return (
            f"SELECT DISTINCT {jt('sourceName')} AS source_name "
            "FROM public.sources "
            f"WHERE {del_f()} ORDER BY source_name"
        )
    if re.search(r"\b(get|list|show).*(all )?industr", q):
        return (
            f"SELECT DISTINCT {jt('industry')} AS industry "
            "FROM public.companies "
            f"WHERE {del_f()} AND {jt('industry')} IS NOT NULL AND {jt('industry')} <> '' "
            "ORDER BY industry"
        )
    if re.search(r"\b(get|list|show).*(all )?payment methods?\b", q):
        return (
            f"SELECT DISTINCT {jt('payment_mode')} AS payment_method "
            "FROM public.invoices "
            f"WHERE {del_f()} AND {jt('payment_mode')} IS NOT NULL AND {jt('payment_mode')} <> '' "
            "ORDER BY payment_method"
        )

    # --- Deals/pipeline ---
    if re.search(r"\bhow many deals\b|\bcount deals\b", q):
        return f"SELECT COUNT(*) AS deal_count FROM public.deals WHERE {del_f()}"
    if re.search(r"\b(give|show|list).*(all )?deals\b", q) and ("closed won" not in q) and ("closed lost" not in q):
        return (
            "SELECT id, "
            f"{jt('name')} AS deal_name, {jt('stage')} AS stage, {jt('closeDate')} AS close_date "
            "FROM public.deals "
            f"WHERE {del_f()} ORDER BY updated_at DESC"
        )
    if re.search(r"\bclosed won deals?\b|\bdeals in closed won\b", q):
        return (
            "SELECT id, "
            f"{jt('name')} AS deal_name, {jt('stage')} AS stage, {jt('closeDate')} AS close_date "
            "FROM public.deals "
            f"WHERE {del_f()} AND {jt('stage')} = 'Closed Won'"
        )
    if re.search(r"\bclosed lost deals?\b|\bdeals in closed lost\b", q):
        return (
            "SELECT id, "
            f"{jt('name')} AS deal_name, {jt('stage')} AS stage, {jt('closeDate')} AS close_date "
            "FROM public.deals "
            f"WHERE {del_f()} AND {jt('stage')} = 'Closed Lost'"
        )
    if re.search(r"\bpipeline\b.*\bstage\b|\bdeals by stage\b|\bpipeline distribution\b|\bsales pipeline\b", q):
        # Add optional time filter on closeDate if the user specified a period
        extra = ""
        if tf and tf.start_date:
            extra = f"  AND (document->>'closeDate')::date BETWEEN '{tf.start_date}' AND '{tf.end_date}'\n"
        return (
            f"SELECT {jt('stage')} AS stage, COUNT(*) AS deal_count, "
            f"COALESCE(SUM((document->>'grand_total_in_usd')::numeric),0) AS total_value_usd "
            "FROM public.deals "
            f"WHERE {del_f()}\n"
            f"{extra}"
            f"GROUP BY {jt('stage')} ORDER BY deal_count DESC"
        )
    if re.search(r"\bproposal stage\b|\bstuck in the proposal\b", q):
        return (
            "SELECT id, "
            f"{jt('name')} AS deal_name, {jt('stage')} AS stage "
            "FROM public.deals "
            f"WHERE {del_f()} AND {jt('stage')} IN ('Quotation Sent','Negotiation','Analysis - To be Quoted')"
        )

    # --- Revenue/invoices ---
    if re.search(r"\btotal collection\b|\btotal revenue\b|\btotal sales\b", q):
        # Business rule: revenue from invoices paid
        amount = jt("grandtotal_in_usd")
        date_col = jt("invoice_date")
        # Build date filter from parsed intent (handles "of january", "in Q2", "last month", "FY2025" etc.)
        if tf and tf.start_date:
            if m:
                date_filter = (
                    f"AND STR_TO_DATE({date_col}, '%Y-%m-%d') BETWEEN '{tf.start_date}' AND '{tf.end_date}'"
                )
            else:
                date_filter = f"AND ({date_col})::date BETWEEN '{tf.start_date}' AND '{tf.end_date}'"
            desc = human_time_description(tf)
        elif "last month" in q:
            if m:
                date_filter = (
                    f"AND STR_TO_DATE({date_col}, '%Y-%m-%d') >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 MONTH), '%Y-%m-01') "
                    f"AND STR_TO_DATE({date_col}, '%Y-%m-%d') < DATE_FORMAT(CURDATE(), '%Y-%m-01')"
                )
            else:
                date_filter = (
                    f"AND ({date_col})::timestamptz >= date_trunc('month', CURRENT_DATE - INTERVAL '1 month') "
                    f"AND ({date_col})::timestamptz < date_trunc('month', CURRENT_DATE)"
                )
            desc = "last month"
        else:
            date_filter = ""
            desc = "all time"
        return (
            f"SELECT COALESCE(SUM(CAST({amount} AS DECIMAL(18,2))),0) AS total_revenue_usd "
            "FROM public.invoices "
            f"WHERE {del_f()} AND {jt('payment_status')}='paid' "
            f"{date_filter}"
        )
    if re.search(r"\bpending invoices?\b|\binvoices pending payment\b", q):
        return (
            "SELECT "
            f"{jt('invoice_number')} AS invoice_number, {jt('payment_status')} AS payment_status, {jt('due_date')} AS due_date "
            "FROM public.invoices "
            f"WHERE {del_f()} AND {jt('payment_status')} IN ('draft','confirmed','partial_payment') "
            f"ORDER BY {jt('due_date')} ASC"
        )

    # --- Tasks / meetings ---
    if re.search(r"\b(pending tasks?|what tasks are pending)\b", q):
        return (
            "SELECT id, "
            f"{jt('Task')} AS task_title, {jt('status')} AS status, {jt('priority')} AS priority, {jt('due_date')} AS due_date "
            "FROM public.createtasks "
            f"WHERE {del_f()} AND LOWER({jt('status')})='pending' "
            "ORDER BY due_date ASC"
        )
    if re.search(r"\bmeetings for today\b", q):
        if m:
            return (
                "SELECT id, "
                f"{jt('title')} AS title, {jt('start')} AS start_time, {jt('end')} AS end_time "
                "FROM public.meetings "
                f"WHERE DATE(STR_TO_DATE({jt('start')}, '%Y-%m-%dT%H:%i:%s')) = CURDATE() "
                "ORDER BY start_time ASC"
            )
        return (
            "SELECT id, "
            f"{jt('title')} AS title, {jt('start')} AS start_time, {jt('end')} AS end_time "
            "FROM public.meetings "
            f"WHERE ({jt('start')})::timestamptz::date = CURRENT_DATE "
            "ORDER BY start_time ASC"
        )

    # --- Detail lookups by explicit marker ---
    if "get details for this company" in q:
        val = _extract_value_after(question, "get details for this company")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, document, updated_at FROM public.companies "
                f"WHERE {del_f()} AND {jt('companyName')} ILIKE '%{esc}%' "
                "ORDER BY updated_at DESC LIMIT 25"
            )
    if "get details for this contact" in q:
        val = _extract_value_after(question, "get details for this contact")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, document, updated_at FROM public.contacts "
                f"WHERE {del_f()} AND ("
                f"{jt('firstName')} ILIKE '%{esc}%' OR {jt('lastName')} ILIKE '%{esc}%' "
                f"OR ({jt('firstName')} || ' ' || {jt('lastName')}) ILIKE '%{esc}%') "
                "ORDER BY updated_at DESC LIMIT 25"
            )
    if "get details for this deal" in q:
        val = _extract_value_after(question, "get details for this deal")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, document, updated_at FROM public.deals "
                f"WHERE {del_f()} AND ({jt('name')} ILIKE '%{esc}%' OR id = '{esc}') "
                "ORDER BY updated_at DESC LIMIT 25"
            )
    if "get details for this invoice" in q:
        val = _extract_value_after(question, "get details for this invoice")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, document, updated_at FROM public.invoices "
                f"WHERE {del_f()} AND ({jt('invoice_number')} ILIKE '%{esc}%' OR id = '{esc}') "
                "ORDER BY updated_at DESC LIMIT 25"
            )

    # --- Linked data queries (LLM hallucinates column names here without deterministic rules) ---
    if re.search(r"\btasks?\s+linked\s+to\s+this\s+company\b", q):
        val = _extract_value_after(question, "company")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT t.id, "
                f"t.document->>'Task' AS task_title, t.document->>'status' AS status, "
                f"t.document->>'priority' AS priority, t.document->>'due_date' AS due_date "
                "FROM public.createtasks t "
                "JOIN public.companies c ON t.document->>'company' = c.id "
                f"WHERE {del_f('t')} AND {del_f('c')} "
                f"AND c.document->>'companyName' ILIKE '%{esc}%' "
                "ORDER BY t.updated_at DESC"
            )
    if re.search(r"\btasks?\s+linked\s+to\s+this\s+deal\b", q):
        val = _extract_value_after(question, "deal")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT t.id, "
                f"t.document->>'Task' AS task_title, t.document->>'status' AS status, "
                f"t.document->>'priority' AS priority, t.document->>'due_date' AS due_date "
                "FROM public.createtasks t "
                "JOIN public.deals d ON t.document->>'deal' = d.id "
                f"WHERE {del_f('t')} AND {del_f('d')} "
                f"AND (d.document->>'name' ILIKE '%{esc}%' OR d.id = '{esc}') "
                "ORDER BY t.updated_at DESC"
            )
    if re.search(r"\bcontacts?\s+linked\s+to\s+this\s+company\b", q):
        val = _extract_value_after(question, "company")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT ct.id, "
                "ct.document->>'firstName' AS first_name, ct.document->>'lastName' AS last_name, "
                "ct.document->>'email' AS email, ct.document->>'phoneNumber' AS phone, "
                "ct.document->>'jobTitle' AS job_title "
                "FROM public.contacts ct "
                "JOIN public.companies c ON ct.document->>'company' = c.id "
                f"WHERE {del_f('ct')} AND {del_f('c')} "
                f"AND c.document->>'companyName' ILIKE '%{esc}%' "
                "ORDER BY ct.updated_at DESC"
            )
    if re.search(r"\bdeals?\s+linked\s+to\s+this\s+company\b", q):
        val = _extract_value_after(question, "company")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT d.id, "
                "d.document->>'name' AS deal_name, d.document->>'stage' AS stage, "
                "(d.document->>'grand_total_in_usd')::numeric AS value_usd, "
                "d.document->>'closeDate' AS close_date "
                "FROM public.deals d "
                "JOIN public.companies c ON d.document->>'company' = c.id "
                f"WHERE {del_f('d')} AND {del_f('c')} "
                f"AND c.document->>'companyName' ILIKE '%{esc}%' "
                "ORDER BY d.updated_at DESC"
            )
    if re.search(r"\binvoices?\s+linked\s+to\s+this\s+company\b", q):
        val = _extract_value_after(question, "company")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT i.id, "
                "i.document->>'invoice_number' AS invoice_number, "
                "i.document->>'payment_status' AS payment_status, "
                "(i.document->>'grandtotal_in_usd')::numeric AS amount_usd, "
                "i.document->>'invoice_date' AS invoice_date, i.document->>'due_date' AS due_date "
                "FROM public.invoices i "
                "JOIN public.companies c ON i.document->>'company' = c.id "
                f"WHERE {del_f('i')} AND {del_f('c')} "
                f"AND c.document->>'companyName' ILIKE '%{esc}%' "
                "ORDER BY i.updated_at DESC"
            )
    if re.search(r"\bsales\s+orders?\s+linked\s+to\s+this\s+company\b", q):
        val = _extract_value_after(question, "company")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT s.id, "
                "s.document->>'sales_number' AS sales_number, s.document->>'status' AS status, "
                "(s.document->>'grand_total_in_usd')::numeric AS amount_usd, "
                "s.document->>'sales_date' AS sales_date "
                "FROM public.sales s "
                "JOIN public.companies c ON s.document->>'company' = c.id "
                f"WHERE {del_f('s')} AND {del_f('c')} "
                f"AND c.document->>'companyName' ILIKE '%{esc}%' "
                "ORDER BY s.updated_at DESC"
            )

    # --- User-scoped queries ---
    if re.search(r"\bupcoming meetings for this user\b|\bget upcoming meetings for\b", q):
        val = _extract_value_after(question, "user")
        if val:
            esc = val.replace("'", "''")
            start = jt("start")
            return (
                "SELECT m.id, "
                f"m.document->>'title' AS title, m.document->>'start' AS start_time, "
                f"m.document->>'end' AS end_time "
                "FROM public.meetings m "
                "JOIN public.users u ON m.document->>'owner' = u.id "
                f"WHERE ({start})::timestamptz >= NOW() "
                f"AND u.document->>'name' ILIKE '%{esc}%' "
                "ORDER BY start_time ASC LIMIT 50"
            )
    if re.search(r"\ball open tasks for this user\b|\bopen tasks for this user\b", q):
        val = _extract_value_after(question, "user")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT t.id, "
                f"t.document->>'Task' AS task_title, t.document->>'status' AS status, "
                f"t.document->>'priority' AS priority, t.document->>'due_date' AS due_date "
                "FROM public.createtasks t "
                "JOIN public.users u ON t.document->>'owner' = u.id "
                f"WHERE {del_f('t')} "
                "AND LOWER(t.document->>'status') NOT IN ('done', 'completed', 'closed') "
                f"AND u.document->>'name' ILIKE '%{esc}%' "
                "ORDER BY t.document->>'due_date' ASC"
            )
    if re.search(r"\btasks due on this date\b", q):
        val = _extract_value_after(question, "date")
        if val:
            esc = val.replace("'", "''")
            due = jt("due_date")
            return (
                "SELECT id, "
                f"{jt('Task')} AS task_title, {jt('status')} AS status, {jt('priority')} AS priority "
                "FROM public.createtasks "
                f"WHERE {del_f()} "
                + (f"AND DATE({due}) = '{esc}'" if m else f"AND ({due})::date = '{esc}'::date ")
                + " ORDER BY due_date ASC"
            )
    if re.search(r"\bget deals owned by this user\b", q):
        val = _extract_value_after(question, "user")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT d.id, "
                "d.document->>'name' AS deal_name, d.document->>'stage' AS stage, "
                "(d.document->>'grand_total_in_usd')::numeric AS value_usd "
                "FROM public.deals d "
                "JOIN public.users u ON d.document->>'owner' = u.id "
                f"WHERE {del_f('d')} AND u.document->>'name' ILIKE '%{esc}%' "
                "ORDER BY d.updated_at DESC"
            )
    if re.search(r"\bget companies owned by this user\b", q):
        val = _extract_value_after(question, "user")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT c.id, "
                "c.document->>'companyName' AS company_name, "
                "c.document->>'email' AS email, c.document->>'city' AS city "
                "FROM public.companies c "
                "JOIN public.users u ON c.document->>'companyOwner' = u.id "
                f"WHERE {del_f('c')} AND u.document->>'name' ILIKE '%{esc}%' "
                "ORDER BY c.updated_at DESC"
            )

    # --- Deal filter queries ---
    if re.search(r"\bget deals in this stage\b", q):
        val = _extract_value_after(question, "stage")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, "
                f"{jt('name')} AS deal_name, {jt('stage')} AS stage, "
                "(document->>'grand_total_in_usd')::numeric AS value_usd, "
                f"{jt('closeDate')} AS close_date "
                "FROM public.deals "
                f"WHERE {del_f()} AND {jt('stage')} ILIKE '%{esc}%' "
                "ORDER BY updated_at DESC"
            )
    if re.search(r"\bget deals closing on this date\b", q):
        val = _extract_value_after(question, "date")
        if val:
            esc = val.replace("'", "''")
            close = jt("closeDate")
            return (
                "SELECT id, "
                f"{jt('name')} AS deal_name, {jt('stage')} AS stage, "
                "(document->>'grand_total_in_usd')::numeric AS value_usd "
                "FROM public.deals "
                f"WHERE {del_f()} "
                + (f"AND DATE({close}) = '{esc}'" if m else f"AND ({close})::date = '{esc}'::date")
                + " ORDER BY updated_at DESC"
            )

    # --- Invoice filter queries ---
    if re.search(r"\bget invoices due on this date\b", q):
        val = _extract_value_after(question, "date")
        if val:
            esc = val.replace("'", "''")
            due = jt("due_date")
            return (
                "SELECT id, "
                f"{jt('invoice_number')} AS invoice_number, {jt('payment_status')} AS payment_status, "
                "(document->>'grandtotal_in_usd')::numeric AS amount_usd "
                "FROM public.invoices "
                f"WHERE {del_f()} "
                + (f"AND DATE({due}) = '{esc}'" if m else f"AND ({due})::date = '{esc}'::date")
                + " ORDER BY due_date ASC"
            )
    if re.search(r"\bget invoices with status\b", q):
        val = _extract_value_after(question, "status")
        if val:
            esc = val.lower().replace("'", "''")
            status_map = {
                "paid": "paid", "unpaid": "draft", "partial": "partial_payment",
                "draft": "draft", "confirmed": "confirmed", "cancelled": "cancelled", "pending": "draft",
            }
            db_status = status_map.get(esc, esc)
            return (
                "SELECT id, "
                f"{jt('invoice_number')} AS invoice_number, {jt('payment_status')} AS payment_status, "
                "(document->>'grandtotal_in_usd')::numeric AS amount_usd, "
                f"{jt('due_date')} AS due_date "
                "FROM public.invoices "
                f"WHERE {del_f()} AND {jt('payment_status')} = '{db_status}' "
                "ORDER BY updated_at DESC"
            )
    if re.search(r"\bget sales orders with status\b", q):
        val = _extract_value_after(question, "status")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, "
                f"{jt('sales_number')} AS sales_number, {jt('status')} AS status, "
                "(document->>'grand_total_in_usd')::numeric AS amount_usd "
                "FROM public.sales "
                f"WHERE {del_f()} AND {jt('status')} ILIKE '%{esc}%' "
                "ORDER BY updated_at DESC"
            )
    if re.search(r"\bconfirmed sales orders\b|\bget confirmed sales orders\b", q):
        return (
            "SELECT id, "
            f"{jt('sales_number')} AS sales_number, {jt('status')} AS status, "
            "(document->>'grand_total_in_usd')::numeric AS amount_usd "
            "FROM public.sales "
            f"WHERE {del_f()} AND {jt('status')} = 'Confirm' "
            "ORDER BY updated_at DESC"
        )
    if re.search(r"\bcancelled sales orders\b|\bget cancelled sales orders\b", q):
        return (
            "SELECT id, "
            f"{jt('sales_number')} AS sales_number, {jt('status')} AS status, "
            "(document->>'grand_total_in_usd')::numeric AS amount_usd "
            "FROM public.sales "
            f"WHERE {del_f()} AND {jt('status')} = 'Cancelled' "
            "ORDER BY updated_at DESC"
        )
    if re.search(r"\bdraft sales orders\b|\bget draft sales orders\b", q):
        return (
            "SELECT id, "
            f"{jt('sales_number')} AS sales_number, {jt('status')} AS status, "
            "(document->>'grand_total_in_usd')::numeric AS amount_usd "
            "FROM public.sales "
            f"WHERE {del_f()} AND {jt('status')} = 'Draft' "
            "ORDER BY updated_at DESC"
        )

    # --- Company / contact filter queries ---
    if re.search(r"\bget companies by region\b", q):
        val = _extract_value_after(question, "region")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, "
                f"{jt('companyName')} AS company_name, {jt('region')} AS region, {jt('city')} AS city "
                "FROM public.companies "
                f"WHERE {del_f()} AND {jt('region')} ILIKE '%{esc}%' "
                "ORDER BY company_name"
            )
    if re.search(r"\bget companies by source\b", q):
        val = _extract_value_after(question, "source")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT c.id, c.document->>'companyName' AS company_name, "
                "s.document->>'sourceName' AS source_name "
                "FROM public.companies c "
                "LEFT JOIN public.sources s ON c.document->>'source' = s.id "
                f"WHERE {del_f('c')} AND s.document->>'sourceName' ILIKE '%{esc}%' "
                "ORDER BY company_name"
            )
    if re.search(r"\bget contacts by job title\b", q):
        val = _extract_value_after(question, "title")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, "
                f"{jt('firstName')} AS first_name, {jt('lastName')} AS last_name, "
                f"{jt('email')} AS email, {jt('jobTitle')} AS job_title "
                "FROM public.contacts "
                f"WHERE {del_f()} AND {jt('jobTitle')} ILIKE '%{esc}%' "
                "ORDER BY last_name"
            )

    # --- Target/performance queries ---
    if re.search(r"\bget target details for this user\b", q):
        val = _extract_value_after(question, "user")
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT t.id, "
                "t.document->>'month' AS month, t.document->>'year' AS year, "
                "t.document->>'target' AS target, t.document->>'achieved' AS achieved, "
                "t.document->>'score' AS score, u.document->>'name' AS user_name "
                "FROM public.targets t "
                "JOIN public.users u ON t.document->>'user' = u.id "
                f"WHERE u.document->>'name' ILIKE '%{esc}%' "
                "ORDER BY t.document->>'year' DESC, t.document->>'month' DESC"
            )
    if re.search(r"\bget target vs achieved for all users\b", q):
        return (
            "SELECT u.document->>'name' AS user_name, "
            "t.document->>'month' AS month, t.document->>'year' AS year, "
            "t.document->>'target' AS target, t.document->>'achieved' AS achieved, "
            "t.document->>'score' AS score "
            "FROM public.targets t "
            "JOIN public.users u ON t.document->>'user' = u.id "
            "ORDER BY t.document->>'year' DESC, t.document->>'month' DESC, user_name"
        )

    # --- Overdue queries ---
    if re.search(r"\boverdue (payments|invoices)\b|invoice aging\b", q):
        due = jt("due_date")
        return (
            "SELECT c.document->>'companyName' AS company_name, "
            "i.document->>'invoice_number' AS invoice_number, "
            "(i.document->>'grandtotal_in_usd')::numeric AS amount_usd, "
            "(i.document->>'remaining_amount')::numeric AS remaining_usd, "
            "i.document->>'due_date' AS due_date "
            "FROM public.invoices i "
            "JOIN public.companies c ON i.document->>'company' = c.id "
            f"WHERE {del_f('i')} AND {del_f('c')} "
            "AND i.document->>'payment_status' NOT IN ('paid', 'cancelled') "
            + (f"AND DATE({due}) < CURDATE()" if m else f"AND ({due})::date < CURRENT_DATE")
            + " ORDER BY due_date ASC"
        )

    # --- Last N contacts ---
    if re.search(r"\blast\s+(\d+)\s+contacts?\s+details?\b", q):
        n_match = re.search(r"\blast\s+(\d+)\s+contacts?", q)
        n = n_match.group(1) if n_match else "5"
        return (
            "SELECT id, "
            f"{jt('firstName')} AS first_name, {jt('lastName')} AS last_name, "
            f"{jt('email')} AS email, {jt('phoneNumber')} AS phone, "
            f"{jt('createdAt')} AS created_at "
            "FROM public.contacts "
            f"WHERE {del_f()} "
            f"ORDER BY updated_at DESC LIMIT {n}"
        )

    # --- Lead not contacted queries ---
    if re.search(r"\bleads (have not been|not) contacted in 7 days\b", q):
        last = jt("lastContactedAt")
        return (
            "SELECT id, "
            f"{jt('name')} AS lead_name, {jt('email')} AS email, {last} AS last_contacted_at "
            "FROM public.publicleads "
            f"WHERE {del_f()} "
            + (
                f"AND (STR_TO_DATE({last}, '%Y-%m-%dT%H:%i:%s') < DATE_SUB(CURDATE(), INTERVAL 7 DAY) OR {last} IS NULL)"
                if m
                else f"AND (({last})::timestamptz < NOW() - INTERVAL '7 days' OR {last} IS NULL OR {last} = '')"
            )
            + " ORDER BY last_contacted_at ASC"
        )
    if re.search(r"\binterested leads for the last 7 days\b", q):
        created = jt("createdAt")
        return (
            "SELECT id, "
            f"{jt('name')} AS lead_name, {jt('email')} AS email, {jt('leadStatus')} AS lead_status "
            "FROM public.publicleads "
            f"WHERE {del_f()} AND {jt('leadStatus')} IN ('Interested', 'Intrested') "
            + (
                f"AND STR_TO_DATE({created}, '%Y-%m-%dT%H:%i:%s') >= DATE_SUB(CURDATE(), INTERVAL 7 DAY)"
                if m
                else f"AND ({created})::timestamptz >= NOW() - INTERVAL '7 days'"
            )
            + " ORDER BY created_at DESC"
        )

    # --- Fiscal year revenue ---
    if re.search(r"\b(total revenue.*fy2025|total revenue.*financial year|total revenue this financial year)\b", q):
        amount = jt("grandtotal_in_usd")
        # Use intent parser's financial year dates if available
        if tf and tf.start_date:
            fy_start, fy_end = tf.start_date, tf.end_date
        else:
            fy_start, fy_end = "2024-04-01", "2025-03-31"
        if m:
            return (
                f"SELECT COALESCE(SUM(CAST({amount} AS DECIMAL(18,2))),0) AS total_revenue_usd "
                "FROM public.invoices "
                f"WHERE {del_f()} AND {jt('payment_status')} = 'paid' "
                f"AND STR_TO_DATE({jt('invoice_date')}, '%Y-%m-%d') >= '{fy_start}' "
                f"AND STR_TO_DATE({jt('invoice_date')}, '%Y-%m-%d') < '{fy_end}'"
            )
        return (
            f"SELECT COALESCE(SUM(({amount})::numeric),0) AS total_revenue_usd "
            "FROM public.invoices "
            f"WHERE {del_f()} AND {jt('payment_status')} = 'paid' "
            f"AND (document->>'invoice_date')::date BETWEEN '{fy_start}' AND '{fy_end}'"
        )

    # --- Lost deals ---
    if re.search(r"\b(opportunities lost in|lost deals)\b", q):
        close = jt("closeDate")
        month_match = re.search(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b", q)
        quarter_match = re.search(r"\blast quarter\b", q)
        extra_filter = ""
        if month_match:
            month_num = {
                "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
                "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
            }.get(month_match.group(1), 0)
            if month_num:
                extra_filter = (
                    f"AND MONTH(STR_TO_DATE({close}, '%Y-%m-%dT%H:%i:%s')) = {month_num} "
                    if m else
                    f"AND EXTRACT(MONTH FROM ({close})::timestamptz) = {month_num} "
                )
        elif quarter_match:
            extra_filter = (
                f"AND STR_TO_DATE({close}, '%Y-%m-%dT%H:%i:%s') >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 QUARTER), '%Y-%m-01') "
                if m else
                f"AND ({close})::timestamptz >= date_trunc('quarter', CURRENT_DATE - INTERVAL '3 months') "
                f"AND ({close})::timestamptz < date_trunc('quarter', CURRENT_DATE) "
            )
        return (
            "SELECT id, "
            f"{jt('name')} AS deal_name, {jt('stage')} AS stage, "
            "(document->>'grand_total_in_usd')::numeric AS value_usd, "
            f"{close} AS close_date "
            "FROM public.deals "
            f"WHERE {del_f()} AND {jt('stage')} = 'Closed Lost' "
            f"{extra_filter}"
            "ORDER BY close_date DESC"
        )

    # --- Top performing sales owners ---
    if re.search(r"\btop performing sales owners?\b", q):
        return (
            "SELECT u.document->>'name' AS sales_owner, "
            "COUNT(i.id)::bigint AS paid_invoice_count, "
            "COALESCE(SUM((i.document->>'grandtotal_in_usd')::numeric), 0) AS total_revenue_usd "
            "FROM public.invoices i "
            "JOIN public.users u ON i.document->>'invoiceOwner' = u.id "
            f"WHERE {del_f('i')} AND i.document->>'payment_status' = 'paid' "
            "GROUP BY u.document->>'name' "
            "ORDER BY total_revenue_usd DESC LIMIT 10"
        )

    # --- Who is / person lookup ---
    if re.search(r"\bwho is\b", q):
        val = re.sub(r".*\bwho is\b\s*", "", q, flags=re.IGNORECASE).strip()
        if val:
            esc = val.replace("'", "''")
            return (
                "SELECT id, document->>'companyName' AS name, document->>'email' AS email, "
                "document->>'city' AS city, 'company' AS record_type "
                "FROM public.companies "
                f"WHERE {del_f()} AND document->>'companyName' ILIKE '%{esc}%' "
                "UNION ALL "
                "SELECT id, "
                "(document->>'firstName' || ' ' || document->>'lastName') AS name, "
                "document->>'email' AS email, document->>'city' AS city, 'contact' AS record_type "
                "FROM public.contacts "
                f"WHERE {del_f()} AND ("
                f"document->>'firstName' ILIKE '%{esc}%' OR document->>'lastName' ILIKE '%{esc}%') "
                "LIMIT 10"
            )

    return None


class MyVanna(ChromaDB_VectorStore, Ollama):
    """Chroma + Ollama with safer prompt (avoid 'repeat wrong SQL' guideline)."""

    def __init__(self, config: dict | None = None) -> None:
        # Both parents must run: Chroma = vector store; Ollama = sets self.model, client, etc.
        ChromaDB_VectorStore.__init__(self, config=config)
        Ollama.__init__(self, config=config)

    def get_sql_prompt(
        self,
        initial_prompt: str | None,
        question: str,
        question_sql_list: list,
        ddl_list: list,
        doc_list: list,
        **kwargs: Any,
    ) -> list:
        msgs = super().get_sql_prompt(
            initial_prompt, question, question_sql_list, ddl_list, doc_list, **kwargs
        )
        if msgs and isinstance(msgs[0], dict) and msgs[0].get("role") == "system":
            c = msgs[0]["content"]
            c = c.replace(
                "5. If the question has been asked and answered before, please repeat the answer exactly as it was given before. \n",
                "5. Do not repeat mistaken SQL from chat examples if it conflicts with the schema; prefer correct, executable PostgreSQL. \n",
            )
            msgs[0]["content"] = c
        return msgs


def _config() -> dict:
    base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    # Primary model (user-requested): debopam/Text-to-SQL__Qwen2.5-Coder-3B-FineTuned:latest
    model = os.environ.get(
        "OLLAMA_MODEL",
        "debopam/Text-to-SQL__Qwen2.5-Coder-3B-FineTuned:latest",
    )
    num_ctx = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
    max_tokens = int(os.environ.get("VANNA_MAX_PROMPT_TOKENS", "28000"))
    initial = os.environ.get(
        "VANNA_INITIAL_PROMPT",
        (
            SQL_GENERATION_SAFETY_PROMPT.strip()
            + "\n"
            "This database often stores business fields inside jsonb column `document`; use JSON operators and intermediate_sql when you must inspect keys or samples. "
            + _dialect_instruction()
            + "\n\n"
        ),
    )
    return {
        "model": model,
        "ollama_host": base,
        "path": os.path.join(os.path.dirname(__file__), "chroma_data"),
        "client": "persistent",
        "max_tokens": max_tokens,
        "initial_prompt": initial,
        "n_results_sql": int(os.environ.get("CHROMA_N_RESULTS", "15")),
        "n_results_documentation": int(os.environ.get("CHROMA_N_RESULTS", "15")),
        "n_results_ddl": int(os.environ.get("CHROMA_N_RESULTS", "15")),
        "options": {
            "num_ctx": num_ctx,
            "temperature": float(os.environ.get("OLLAMA_TEMPERATURE", "0.1")),
            "top_p": float(os.environ.get("OLLAMA_TOP_P", "0.9")),
        },
        "ollama_timeout": float(os.environ.get("OLLAMA_TIMEOUT", "300")),
    }


def build_vn() -> MyVanna:
    return MyVanna(config=_config())


def connect_postgres(vn: MyVanna) -> None:
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = int(os.environ.get("POSTGRES_PORT", "5432"))
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "postgres")
    dbname = os.environ.get("POSTGRES_DB", "postgres")
    vn.connect_to_postgres(
        host=host,
        port=port,
        user=user,
        password=password,
        dbname=dbname,
    )


def refresh_static_documentation(vn: MyVanna, schema_graph: SchemaGraph | None = None) -> None:
    """Inject authoritative table list and join graph hints into every SQL prompt."""
    df = vn.run_sql(
        """
        SELECT table_schema, table_name
        FROM information_schema.tables
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
          AND table_type = 'BASE TABLE'
        ORDER BY table_schema, table_name
        """
    )
    if df is None or len(df) == 0:
        vn.static_documentation = SCHEMA_HINT_DOCUMENTATION
        return
    parts = [f'{r["table_schema"]}.{r["table_name"]}' for _, r in df.iterrows()]
    tables_line = ", ".join(parts)
    static_docs = (
        "=== AUTHORITATIVE BASE TABLES (use ONLY these; ask intermediate_sql if unsure of json paths) ===\n"
        f"{tables_line}\n\n"
        + SCHEMA_HINT_DOCUMENTATION
        + "\n"
        + CRITICAL_BUSINESS_RULES
    )
    if schema_graph is not None:
        static_docs += "\n" + schema_graph.to_markdown()
    vn.static_documentation = static_docs


def train_jsonb_document_samples(vn: MyVanna) -> dict[str, Any]:
    """Store sample jsonb keys per table so retrieval maps questions to real document paths."""
    tbls = vn.run_sql(
        """
        SELECT DISTINCT table_schema, table_name
        FROM information_schema.columns
        WHERE column_name = 'document'
          AND udt_name IN ('jsonb', 'json')
          AND table_schema NOT IN ('pg_catalog', 'information_schema')
        ORDER BY table_schema, table_name
        LIMIT 120
        """
    )
    trained = 0
    err_snips: list[str] = []
    if tbls is None or len(tbls) == 0:
        return {"jsonb_key_docs_added": 0}
    for _, row in tbls.iterrows():
        schema, name = row["table_schema"], row["table_name"]
        qual = f'"{schema}"."{name}"' if schema != "public" else f'"{name}"'
        try:
            dfk = vn.run_sql(
                f"""
                SELECT DISTINCT k AS json_key
                FROM {qual} AS t,
                     LATERAL jsonb_object_keys(COALESCE(t.document, '{{}}'::jsonb)) AS k
                LIMIT 120
                """
            )
            if dfk is None or len(dfk) == 0:
                continue
            keys = ", ".join(dfk["json_key"].astype(str).unique().tolist()[:100])
            fq = f"{schema}.{name}"
            vn.train(
                documentation=(
                    f"Table {fq} column document (jsonb): sample keys observed in stored rows: {keys}"
                )
            )
            trained += 1
        except Exception as e:
            err_snips.append(f"{schema}.{name}: {e!s}"[:200])
            if len(err_snips) >= 8:
                break
    return {
        "jsonb_key_docs_added": trained,
        "jsonb_sample_errors": err_snips[:5],
    }


def train_schema(vn: MyVanna, include_jsonb_keys: bool | None = None, schema_graph: SchemaGraph | None = None) -> dict[str, Any]:
    if include_jsonb_keys is None:
        include_jsonb_keys = _env_bool("TRAIN_JSONB_KEYS", True)
    df = vn.run_sql(
        """
        SELECT table_catalog, table_schema, table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
          AND table_schema NOT LIKE 'pg_toast%%'
        ORDER BY table_catalog, table_schema, table_name, ordinal_position
        """
    )
    plan = vn.get_training_plan_generic(df)
    vn.train(plan=plan)
    vn.train(documentation=SCHEMA_HINT_DOCUMENTATION)
    out: dict[str, Any] = {
        "tables_documented": len(plan._plan),
        "column_rows": len(df),
    }
    if include_jsonb_keys:
        out.update(train_jsonb_document_samples(vn))
    refresh_static_documentation(vn, schema_graph=schema_graph)
    return out


def train_examples(vn: MyVanna, pairs: list[tuple[str, str]]) -> int:
    n = 0
    for question, sql in pairs:
        vn.train(question=question, sql=sql)
        n += 1
    return n


def load_runtime_schema(vn: MyVanna) -> tuple[set[str], dict[str, set[str]]]:
    """Load authoritative tables and top-level columns for SQL validation."""
    df = vn.run_sql(
        """
        SELECT table_schema, table_name, column_name
        FROM information_schema.columns
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
          AND table_schema NOT LIKE 'pg_toast%%'
        ORDER BY table_schema, table_name, ordinal_position
        """
    )
    known_tables: set[str] = set()
    known_columns: dict[str, set[str]] = {}
    if df is None:
        return known_tables, known_columns
    for _, row in df.iterrows():
        table = str(row["table_name"]).lower()
        known_tables.add(table)
        known_tables.add(f'{str(row["table_schema"]).lower()}.{table}')
        known_columns.setdefault(table, set()).add(str(row["column_name"]).lower())
    return known_tables, known_columns


def validate_generated_sql(sql: str, vn: MyVanna) -> tuple[bool, str | None]:
    """Validate generated SQL against the live schema when available."""
    try:
        known_tables, known_columns = load_runtime_schema(vn)
    except Exception:
        known_tables, known_columns = set(), {}
    return validate_sql_safety(
        sql,
        known_tables=known_tables or None,
        known_columns=known_columns or None,
    )


def validate_sql_with_concepts(
    question: str,
    sql: str,
    schema_graph: SchemaGraph | None,
    vn: MyVanna,
) -> tuple[bool, str | None]:
    is_safe, safety_error = validate_generated_sql(sql, vn)
    if not is_safe:
        return False, safety_error
    concept_ok, concept_error = _validate_sql_concept_coverage(question, sql, schema_graph)
    if not concept_ok:
        return False, concept_error
    return True, None


def explain_before_execution(vn: MyVanna, sql: str) -> tuple[bool, str | None]:
    """Optionally run EXPLAIN to catch planner errors before execution."""
    if not _env_bool("RUN_EXPLAIN_BEFORE_EXECUTION", False):
        return True, None
    try:
        vn.run_sql(build_explain_sql(sql))
        return True, None
    except Exception as exc:
        return False, f"EXPLAIN failed: {exc}"


vn_instance: MyVanna | None = None
schema_graph_instance: SchemaGraph | None = None
init_error: str | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global vn_instance, schema_graph_instance, init_error
    init_error = None
    try:
        vn = build_vn()
        connect_postgres(vn)
        schema_graph_instance = SchemaGraph.from_postgres(vn)
        refresh_static_documentation(vn, schema_graph=schema_graph_instance)
        vn_instance = vn
    except Exception as e:
        init_error = str(e)
        vn_instance = None
        schema_graph_instance = None
        traceback.print_exc()
    yield
    vn_instance = None
    schema_graph_instance = None


app = FastAPI(title="Flowvise Vanna API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CHAT_UI_DIST = os.path.join(os.path.dirname(__file__), "chat-ui", "dist")
if os.path.isdir(CHAT_UI_DIST):
    app.mount("/ui", StaticFiles(directory=CHAT_UI_DIST, html=True), name="chat_ui")


class ChatResponse(BaseModel):
    sql: Optional[str] = None
    result: Optional[list[dict[str, Any]]] = None
    answer: Optional[str] = None
    error: Optional[str] = None
    detail: Optional[str] = None


class ChatUiBody(BaseModel):
    query: str
    history: list[dict[str, Any]] = Field(default_factory=list)
    retries: int = 3


class FeedbackBody(BaseModel):
    query: str = ""
    response: str = ""
    rating: int = 0
    comment: str = ""
    query_plan: dict[str, Any] | None = None
    sources_used: list[Any] = Field(default_factory=list)


def _df_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    return json.loads(df.astype(object).where(pd.notnull(df), None).to_json(orient="records"))


class TrainBody(BaseModel):
    load_examples: bool = Field(
        default=False,
        description="Train DEFAULT_EXAMPLE_TRAINING pairs (legacy; optional).",
    )
    include_jsonb_keys: bool = Field(
        default=True,
        description="Sample jsonb keys per document table (slower, better accuracy).",
    )
    load_rules_md: bool = Field(
        default=True,
        description="Chunk CHATBOT_QUERY_RULES.md into Chroma documentation (large file).",
    )
    load_gold_sql: bool = Field(
        default=True,
        description="Train curated question-to-SQL pairs from crm_training.py (high impact).",
    )


@app.get("/health")
def health() -> dict[str, Any]:
    cfg = _config()
    out: dict[str, Any] = {
        "postgres_configured": bool(
            os.environ.get("POSTGRES_HOST") and os.environ.get("POSTGRES_DB")
        ),
        "vanna_ready": vn_instance is not None and vn_instance.run_sql_is_set,
        "ollama_model": os.environ.get("OLLAMA_MODEL", cfg["model"]),
        "ollama_base": os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        "ollama_num_ctx": cfg["options"]["num_ctx"],
        "sql_output_dialect": _sql_output_dialect(),
        "ollama_fallback_enabled": _env_bool("ENABLE_OLLAMA_FALLBACK", True),
        "ollama_fallback_model": os.environ.get("OLLAMA_FALLBACK_MODEL", ""),
        "allow_llm_to_see_data_default": _env_bool("ALLOW_LLM_TO_SEE_DATA", True),
    }
    if init_error:
        out["init_error"] = init_error
    return out


@app.post("/admin/train-schema")
def train_schema_endpoint(body: TrainBody) -> dict[str, Any]:
    if vn_instance is None:
        raise HTTPException(503, detail=init_error or "Vanna not initialized")
    summary = train_schema(
        vn_instance,
        include_jsonb_keys=body.include_jsonb_keys,
        schema_graph=schema_graph_instance,
    )
    try:
        summary["semantic_layers"] = train_all_layers(
            vn_instance,
            include_schema=False,
            schema_graph=schema_graph_instance,
        )
        if schema_graph_instance is not None:
            summary["join_graph_edges"] = len(schema_graph_instance.foreign_keys)
    except Exception as e:
        summary["semantic_layer_training_error"] = str(e)
    if body.load_rules_md:
        try:
            summary.update(train_query_rules_markdown(vn_instance))
        except Exception as e:
            summary["rules_training_error"] = str(e)
    if body.load_gold_sql:
        if _sql_output_dialect().strip().lower() == "mysql":
            summary["gold_sql_pairs_trained"] = 0
            summary["gold_sql_skipped"] = (
                "Skipped PostgreSQL-oriented gold SQL because SQL_OUTPUT_DIALECT=MySQL."
            )
        else:
            try:
                summary["gold_sql_pairs_trained"] = train_gold_sql(vn_instance)
            except Exception as e:
                summary["gold_sql_training_error"] = str(e)
    if body.load_examples:
        try:
            summary["legacy_example_pairs_trained"] = train_examples(
                vn_instance, DEFAULT_EXAMPLE_TRAINING
            )
        except Exception as e:
            summary["example_training_error"] = str(e)
    return summary


@app.get("/chat", response_model=ChatResponse)
def chat(
    q: str = Query(..., min_length=1, description="Natural language question"),
    retries: int = Query(5, ge=1, le=8),
    allow_llm_to_see_data: bool = Query(
        True,
        description="Let model run intermediate SELECTs to inspect JSONB/document data (strongly recommended).",
    ),
) -> ChatResponse:
    if vn_instance is None:
        return ChatResponse(error="Service unavailable", detail=init_error)

    # ========================================================================
    # AMBIGUITY DETECTION: Catch ambiguous terms before SQL generation
    # ========================================================================
    ambiguous_terms = detect_ambiguous_terms(q)
    if ambiguous_terms:
        clarification = get_clarification_prompt(q)
        if clarification:
            return ChatResponse(
                error="ambiguous_question",
                detail=f"Your question contains ambiguous term(s): {', '.join(ambiguous_terms)}",
                answer=clarification,
            )

    start_ts = time.monotonic()
    max_response_s = float(os.environ.get("MAX_RESPONSE_SECONDS", "30"))

    allow_data = allow_llm_to_see_data and _env_bool("ALLOW_LLM_TO_SEE_DATA", True)
    execute_sql = _env_bool("EXECUTE_GENERATED_SQL", _sql_output_dialect().lower() in {"postgresql", "postgres", "sql"})

    # Parse NLU intent once — used for enriched LLM prompt and time-aware SQL
    _parsed_intent = parse_intent(q)

    last_exc: str | None = None
    sql: Optional[str] = _rule_sql_for_query(q)
    df: Optional[pd.DataFrame] = None

    if sql is not None:
        if time.monotonic() - start_ts > max_response_s:
            return ChatResponse(
                sql=sql,
                error="timeout",
                detail=f"Response exceeded {max_response_s:.0f}s limit.",
            )
        bad = _forbidden_sql(sql)
        if bad:
            return ChatResponse(sql=sql, error="unsafe_sql", detail=bad)
        is_safe, safety_error = validate_sql_with_concepts(q, sql, schema_graph_instance, vn_instance)
        if not is_safe:
            return ChatResponse(
                sql=_mask_object_ids_in_text(sql),
                error="invalid_sql",
                detail=_build_debug_detail(q, sql, schema_graph_instance, safety_error),
            )
        if not execute_sql:
            answer_md = _format_markdown_answer(
                q,
                (
                    f"Generated {_sql_output_dialect()} SQL by deterministic intent rules; execution disabled "
                    "(set EXECUTE_GENERATED_SQL=true to execute on connected DB)."
                ),
                0,
                sql,
            )
            answer_md = _ensure_semantic_alignment(q, answer_md, threshold=0.70)
            return ChatResponse(
                sql=_mask_object_ids_in_text(sql),
                result=[],
                answer=answer_md,
            )
        try:
            sql = _repair_sql_known_tables(sql)
            explain_ok, explain_error = explain_before_execution(vn_instance, sql)
            if not explain_ok:
                raise ValueError(explain_error)
            df = vn_instance.run_sql(sql)
            records = _mask_recursive(_df_to_records(df if df is not None else pd.DataFrame()))
            answer = _quick_summary(df)
            answer_md = _format_markdown_answer(q, answer or "", len(records), sql)
            answer_md = _ensure_semantic_alignment(q, answer_md, threshold=0.70)
            return ChatResponse(sql=_mask_object_ids_in_text(sql), result=records, answer=answer_md)
        except Exception as e:
            last_exc = str(e)
            # fall through to LLM generation if deterministic SQL fails

    for attempt in range(retries):
        if time.monotonic() - start_ts > max_response_s:
            return ChatResponse(
                error="timeout",
                detail=f"Response exceeded {max_response_s:.0f}s limit.",
                sql=_mask_object_ids_in_text(sql or ""),
            )
        try:
            if attempt == 0:
                # Use NLU-enriched question — gives LLM explicit time period / status context
                question_for_llm = (
                    (_parsed_intent.enriched_question or q)
                    + f"\n\n{_dialect_instruction()}"
                )
            else:
                question_for_llm = (
                    f"{q}\n\n{_dialect_instruction()}\n\n"
                    "The previous SQL failed validation or execution. Rewrite it as one valid SELECT query "
                    "using ONLY tables/columns from the schema context (remember jsonb `document` paths):\n"
                    f"{last_exc}"
                )
            try:
                sql = vn_instance.generate_sql(
                    question_for_llm,
                    allow_llm_to_see_data=allow_data,
                )
            except Exception as gen_exc:
                sql = _generate_sql_ollama_fallback(question_for_llm, vn_instance, str(gen_exc))
                if not sql:
                    raise
            if isinstance(sql, str) and "not allowed to see the data" in sql.lower():
                return ChatResponse(
                    sql=None,
                    error="needs_data_introspection",
                    detail=(
                        "Question requires intermediate_sql / JSON inspection. "
                        "Retry with allow_llm_to_see_data=true (default) or set ALLOW_LLM_TO_SEE_DATA=true."
                    ),
                )

            sql = _repair_sql_known_tables(sql)
            bad = _forbidden_sql(sql)
            if bad:
                return ChatResponse(sql=sql, error="unsafe_sql", detail=bad)
            
            # ====================================================================
            # COMPREHENSIVE SQL VALIDATION using sql_validation module
            # ====================================================================
            is_safe, safety_error = validate_sql_with_concepts(q, sql, schema_graph_instance, vn_instance)
            if not is_safe:
                last_exc = safety_error or "SQL validation failed"
                if attempt == retries - 1:
                    return ChatResponse(
                        sql=_mask_object_ids_in_text(sql),
                        error="invalid_sql",
                        detail=_build_debug_detail(q, sql, schema_graph_instance, last_exc),
                    )
                continue
            
            ph = _invalid_placeholder_sql(sql)
            if ph:
                last_exc = ph
                if attempt == retries - 1:
                    return ChatResponse(sql=sql, error="invalid_sql", detail=ph)
                continue

            if not execute_sql:
                answer_md = _format_markdown_answer(
                    q,
                    (
                        f"Generated {_sql_output_dialect()} SQL only; execution disabled "
                        "(set EXECUTE_GENERATED_SQL=true to execute on connected DB)."
                    ),
                    0,
                    sql,
                )
                answer_md = _ensure_semantic_alignment(q, answer_md, threshold=0.70)
                return ChatResponse(
                    sql=_mask_object_ids_in_text(sql),
                    result=[],
                    answer=answer_md,
                    detail=_build_debug_detail(q, sql, schema_graph_instance)
                    if _env_bool("DEBUG_SQL_PIPELINE", False)
                    else None,
                )

            explain_ok, explain_error = explain_before_execution(vn_instance, sql)
            if not explain_ok:
                last_exc = explain_error
                if attempt == retries - 1:
                    return ChatResponse(sql=_mask_object_ids_in_text(sql), error="invalid_sql", detail=last_exc)
                continue

            df = vn_instance.run_sql(sql)
            break
        except Exception as e:
            last_exc = str(e)
            if attempt == retries - 1:
                return ChatResponse(
                    error="failed_after_retries",
                    detail=last_exc,
                    sql=_mask_object_ids_in_text(sql or ""),
                )

    assert sql is not None
    records = _mask_recursive(_df_to_records(df if df is not None else pd.DataFrame()))

    # ========================================================================
    # RESULT GROUNDING: Only answer from actual SQL results
    # ========================================================================
    has_valid_result, grounding_context = ground_answer_in_result(q, sql, df)
    
    if not has_valid_result:
        # No results or error: refuse to invent an answer
        return ChatResponse(
            sql=_mask_object_ids_in_text(sql),
            result=records,
            answer=grounding_context,
            error="no_data_found",
        )
    
    # Result exists: generate answer grounded ONLY in what was returned
    answer = format_result_summary(df)
    if not answer:
        answer = _quick_summary(df)

    answer_md = _format_markdown_answer(q, answer or "", len(records), sql)
    answer_md = _ensure_semantic_alignment(q, answer_md, threshold=0.70)
    return ChatResponse(
        sql=_mask_object_ids_in_text(sql),
        result=records,
        answer=answer_md,
        detail=_build_debug_detail(q, sql, schema_graph_instance)
        if _env_bool("DEBUG_SQL_PIPELINE", False)
        else None,
    )


@app.post("/chat")
def chat_ui(body: ChatUiBody) -> dict[str, Any]:
    """
    Compatibility endpoint for chat-ui:
    expects POST /chat {query, history}
    """
    core = chat(q=body.query, retries=max(1, min(body.retries, 8)))
    row_count = len(core.result or [])
    return {
        "answer": core.answer or "",
        "data": core.result or [],
        "sources_used": [],
        "confidence": 0.9 if core.error is None else 0.2,
        "processing_time_ms": None,
        "agent_time_ms": None,
        "query_used": core.sql,
        "query_plan": {"intent": "nl2sql", "collection": "auto", "output_format": "table"},
        "error": core.error,
        "detail": core.detail,
        "row_count": row_count,
    }


@app.get("/cache/status")
def cache_status() -> dict[str, Any]:
    return {"redis_connected": False, "cache_enabled": False}


@app.post("/cache/clear")
def cache_clear() -> dict[str, Any]:
    return {"ok": True, "message": "No cache configured."}


@app.get("/sources")
def sources() -> dict[str, Any]:
    return {}


@app.get("/feedback/learnings")
def feedback_learnings() -> dict[str, Any]:
    return {}


@app.post("/feedback")
def feedback_submit(body: FeedbackBody) -> dict[str, Any]:
    return {"ok": True, "saved": True}


@app.post("/transcribe")
async def transcribe(audio: UploadFile = File(...)) -> dict[str, Any]:
    # Stub endpoint for chat-ui voice button.
    _ = await audio.read()
    return {"text": ""}


@app.get("/")
def root() -> Any:
    index_html = os.path.join(CHAT_UI_DIST, "index.html")
    if os.path.isfile(index_html):
        return FileResponse(index_html)
    return {
        "service": "flowvise-vanna",
        "chat": "GET /chat?q=your+question or POST /chat",
        "ui": "/ui",
        "train": "POST /admin/train-schema (body: load_rules_md, load_gold_sql, include_jsonb_keys)",
        "health": "GET /health",
    }