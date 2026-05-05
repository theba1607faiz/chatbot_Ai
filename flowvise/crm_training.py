"""
Three-layer Vanna training for Flowvise CRM.

Layer 1: schema / DDL from PostgreSQL metadata.
Layer 2: business glossary and domain documentation.
Layer 3: curated natural-language question to SQL examples.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

try:
    from business_definitions import BUSINESS_GLOSSARY, ENUM_MAPPINGS, SAFE_TABLES
except ImportError:
    BUSINESS_GLOSSARY = {}
    ENUM_MAPPINGS = {}
    SAFE_TABLES = {}

from schema_graph import SchemaGraph
from training_examples import JOIN_HEAVY_EXAMPLES


BUSINESS_DEFINITIONS = BUSINESS_GLOSSARY

DOMAIN_RULES = """
=== CRM / FLOWVISE DOMAIN RULES (PostgreSQL + document jsonb) ===
- Most synced Mongo tables expose id, document (jsonb), and updated_at.
- Business fields usually live under document->>'key', not as SQL columns.
- Apply soft delete filters where available: COALESCE((document->>'deleted')::boolean, false) = false.
- Revenue/sales totals mean paid invoice revenue unless the user explicitly asks for sales orders.
- Paid revenue source: public.invoices document->>'grandtotal_in_usd' where document->>'payment_status' = 'paid'.
- Deal stage values are exact Title Case strings such as 'Closed Won', 'Closed Lost', 'Quotation Sent', 'Negotiation', and 'Analysis - To be Quoted'.
- Do not use slug enum values such as closed_won.
- Open deals have empty dealWonAt and dealLostAt and are not in Closed Won / Closed Lost.
- Proposal-like deals map to Quotation Sent, Negotiation, or Analysis - To be Quoted.
- Company/customer name is document->>'companyName'. Contact person names are firstName and lastName.
- Invoice fields include invoice_number, invoice_date, due_date, payment_status, and grandtotal_in_usd.
- Sales order fields in public.sales include sales_number, status, grand_total, and sales_date.
- Some legacy lead data may spell interested as 'Intrested'. Match exact stored values when filtering.
- If a JSON path is unknown, ask for schema/key inspection or generate intermediate_sql only when data introspection is enabled.
"""

CRITICAL_BUSINESS_RULES = DOMAIN_RULES


def load_ddl_from_postgres(vn: Any) -> tuple[Any, Any]:
    """
    Load PostgreSQL column metadata and create Vanna's generic training plan.

    Returns the raw information_schema dataframe and the generated plan so the
    caller can train it and report stats.
    """
    columns_df = vn.run_sql(
        """
        SELECT table_catalog, table_schema, table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
          AND table_schema NOT LIKE 'pg_toast%%'
        ORDER BY table_catalog, table_schema, table_name, ordinal_position
        """
    )
    return columns_df, vn.get_training_plan_generic(columns_df)


def load_documentation_strings(schema_graph: SchemaGraph | None = None) -> list[str]:
    """Return business documentation strings for Vanna documentation training."""
    docs = [DOMAIN_RULES, _build_glossary_documentation(), _build_enum_documentation(), _build_safe_schema_documentation()]
    if schema_graph is not None:
        docs.append(_build_join_graph_documentation(schema_graph))
    return [doc for doc in docs if doc and doc.strip()]


def _build_join_graph_documentation(schema_graph: SchemaGraph) -> str:
    """Document foreign key and join hints discovered from PostgreSQL."""
    lines = ["=== DISCOVERED JOIN PATHS ==="]
    lines.extend(schema_graph.get_join_documentation())
    lines.append("Use these join paths to map related entities: prefer JOINs on FK/PK fields, not json document guessing.")
    return "\n".join(lines)


def load_question_sql_examples(
    examples: dict[str, list[tuple[str, str]]] | None = None,
    external_file: str | Path | None = None,
) -> list[tuple[str, str]]:
    """
    Load curated question-SQL examples from a Python mapping and optional file.

    External file format is intentionally simple:
      Question text
      ```sql
      SELECT ...
      ```
    Blank lines outside SQL blocks are ignored.
    """
    pairs: list[tuple[str, str]] = []
    grouped = examples or TRAINING_EXAMPLES
    for category_pairs in grouped.values():
        pairs.extend(category_pairs)
    if external_file:
        pairs.extend(_load_examples_from_markdownish_file(external_file))
    return pairs


def seed_questions_from_queries_txt(path: str | Path | None = None, limit: int = 80) -> list[str]:
    """Load user-style seed questions from queries.txt for future curation."""
    root = Path(__file__).resolve().parent
    queries_path = Path(path) if path else root / "queries.txt"
    if not queries_path.is_file():
        return []
    raw = queries_path.read_text(encoding="utf-8", errors="replace")
    questions: list[str] = []
    for line in raw.splitlines():
        cleaned = re.sub(r"^\s*\d+[\.\)]?\s*", "", line).strip(" -\t")
        if not cleaned or cleaned.endswith(":") or cleaned.startswith("="):
            continue
        if "[" in cleaned and "]" in cleaned:
            cleaned = re.sub(r"\s*\[[^\]]+\]", "", cleaned).strip()
        if len(cleaned.split()) >= 3:
            questions.append(cleaned)
        if len(questions) >= limit:
            break
    return questions


def _build_glossary_documentation() -> str:
    """Convert BUSINESS_GLOSSARY into Vanna documentation."""
    if not BUSINESS_GLOSSARY:
        return ""
    lines = ["=== BUSINESS GLOSSARY (Definitions + Field Mappings) ==="]
    for term, definition in sorted(BUSINESS_GLOSSARY.items()):
        lines.append(f"\nTerm: {term}")
        lines.append(f"Definition: {definition.get('definition', 'N/A')}")
        if definition.get("source"):
            lines.append(f"Source: {definition['source']}")
        if definition.get("requires_clarification"):
            lines.append(f"Clarify before SQL: {definition.get('clarification_question')}")
        for filter_rule in definition.get("filters", []):
            lines.append(f"Filter: {filter_rule}")
    return "\n".join(lines)


def _build_enum_documentation() -> str:
    """Convert enum mappings into Vanna documentation."""
    if not ENUM_MAPPINGS:
        return ""
    lines = ["=== ENUM VALUE MAPPINGS (Use Exact Stored Values) ==="]
    for field, mappings in sorted(ENUM_MAPPINGS.items()):
        lines.append(f"\nField: {field}")
        for user_term, db_value in sorted(mappings.items()):
            lines.append(f"{user_term} -> {db_value}")
    return "\n".join(lines)


def _build_safe_schema_documentation() -> str:
    """Document known JSON fields for important CRM tables."""
    if not SAFE_TABLES:
        return ""
    lines = ["=== CURATED SAFE TABLE MAP ==="]
    for table, info in sorted(SAFE_TABLES.items()):
        fields = ", ".join(info.get("document_fields", []))
        columns = ", ".join(info.get("columns", ["id", "document", "updated_at"]))
        lines.append(f"Table public.{table}: columns={columns}; document fields={fields}")
    return "\n".join(lines)


def _load_examples_from_markdownish_file(path: str | Path) -> list[tuple[str, str]]:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    pairs: list[tuple[str, str]] = []
    pattern = re.compile(r"(?P<q>[^\n`][^\n]+)\n```sql\s*(?P<sql>.*?)```", re.IGNORECASE | re.DOTALL)
    for match in pattern.finditer(text):
        question = match.group("q").strip()
        sql = match.group("sql").strip().rstrip(";")
        if question and sql:
            pairs.append((question, sql))
    return pairs


# Curated examples grouped by retrieval intent. Add new examples to the closest
# category and keep SQL tested against the live database.
TRAINING_EXAMPLES: dict[str, list[tuple[str, str]]] = {
    "ranking": [
        (
            "Top 10 customers by revenue",
            """SELECT c.id, c.document->>'companyName' AS company_name,
  COALESCE(SUM((i.document->>'grandtotal_in_usd')::numeric), 0) AS paid_revenue_usd
FROM public.companies c
JOIN public.invoices i ON i.document->>'company' = c.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
GROUP BY c.id, c.document->>'companyName'
ORDER BY paid_revenue_usd DESC
LIMIT 10""",
        ),
        (
            "Highest value deals",
            """SELECT id, document->>'name' AS deal_name, document->>'stage' AS stage,
  (document->>'grand_total_in_usd')::numeric AS value_usd
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
ORDER BY value_usd DESC NULLS LAST
LIMIT 10""",
        ),
        (
            "Top products by quantity",
            """SELECT item->>'name' AS product_name,
  SUM((item->>'quantity')::numeric) AS total_quantity
FROM public.sales s
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(s.document->'items', '[]'::jsonb)) AS item
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
GROUP BY item->>'name'
ORDER BY total_quantity DESC
LIMIT 10""",
        ),
        (
            "Sales reps with most closed won deals this quarter",
            """SELECT document->>'owner' AS owner, COUNT(*)::bigint AS closed_won_deals
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Won'
  AND (document->>'closeDate')::timestamptz >= date_trunc('quarter', CURRENT_DATE)
  AND (document->>'closeDate')::timestamptz < date_trunc('quarter', CURRENT_DATE + INTERVAL '3 months')
GROUP BY document->>'owner'
ORDER BY closed_won_deals DESC""",
        ),
    ],
    "time_based": [
        (
            "Total revenue last month",
            """SELECT COALESCE(SUM((document->>'grandtotal_in_usd')::numeric), 0) AS total_paid_revenue_usd
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' = 'paid'
  AND (document->>'invoice_date')::timestamptz >= date_trunc('month', CURRENT_DATE - INTERVAL '1 month')
  AND (document->>'invoice_date')::timestamptz < date_trunc('month', CURRENT_DATE)""",
        ),
        (
            "New leads this week",
            """SELECT id, document->>'name' AS lead_name, document->>'email' AS email,
  document->>'createdAt' AS created_at
FROM public.publicleads
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'createdAt')::timestamptz >= date_trunc('week', CURRENT_DATE)
ORDER BY created_at DESC""",
        ),
        (
            "Invoices due this week",
            """SELECT id, document->>'invoice_number' AS invoice_number,
  document->>'due_date' AS due_date, document->>'payment_status' AS payment_status
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'due_date')::date >= CURRENT_DATE
  AND (document->>'due_date')::date < CURRENT_DATE + INTERVAL '7 days'
ORDER BY due_date ASC""",
        ),
        (
            "Meetings for today",
            """SELECT id, document->>'title' AS title, document->>'start' AS start_time,
  document->>'end' AS end_time
FROM public.meetings
WHERE (document->>'start')::timestamptz::date = CURRENT_DATE
ORDER BY start_time ASC""",
        ),
    ],
    "customer_analysis": [
        (
            "Customers with no business in 3 months",
            """SELECT id, document->>'companyName' AS company_name,
  document->>'lastBusinessDate' AS last_business_date
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND NULLIF(document->>'lastBusinessDate', '') IS NOT NULL
  AND (document->>'lastBusinessDate')::timestamptz < NOW() - INTERVAL '3 months'
ORDER BY last_business_date ASC""",
        ),
        (
            "Get account details for Acme",
            """SELECT id, document, updated_at
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'companyName' ILIKE '%Acme%'
ORDER BY updated_at DESC
LIMIT 25""",
        ),
        (
            "Contacts linked to a company",
            """SELECT ct.id, ct.document->>'firstName' AS first_name,
  ct.document->>'lastName' AS last_name, ct.document->>'email' AS email
FROM public.contacts ct
JOIN public.companies c ON c.id = ct.document->>'company'
WHERE COALESCE((ct.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyName' ILIKE '%Acme%'""",
        ),
        (
            "Conversion rate from lead to customer",
            """SELECT COUNT(*) AS total_accounts,
  COUNT(CASE WHEN NULLIF(document->>'leadWonAt', '') IS NOT NULL THEN 1 END) AS converted_accounts,
  ROUND(COUNT(CASE WHEN NULLIF(document->>'leadWonAt', '') IS NOT NULL THEN 1 END) * 100.0 / NULLIF(COUNT(*), 0), 2) AS conversion_rate_pct
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false""",
        ),
    ],
    "product_analysis": [
        (
            "Products under this technology",
            """SELECT id, document->>'name' AS product_name, document->>'technology' AS technology
FROM public.products
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'technology' ILIKE '%React%'
ORDER BY product_name""",
        ),
        (
            "Product list for sales order",
            """SELECT s.document->>'sales_number' AS sales_number,
  item->>'name' AS product_name, item->>'quantity' AS quantity,
  item->>'total' AS line_total
FROM public.sales s
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(s.document->'items', '[]'::jsonb)) AS item
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
  AND s.document->>'sales_number' = 'SO00001'""",
        ),
        (
            "Best product and project type combinations by value",
            """SELECT item->>'name' AS product_name, item->>'project_type' AS project_type,
  SUM((item->>'total')::numeric) AS total_value
FROM public.sales s
CROSS JOIN LATERAL jsonb_array_elements(COALESCE(s.document->'items', '[]'::jsonb)) AS item
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
GROUP BY item->>'name', item->>'project_type'
ORDER BY total_value DESC
LIMIT 20""",
        ),
    ],
    "geography": [
        (
            "Companies in Ahmedabad",
            """SELECT id, document->>'companyName' AS company_name,
  document->>'city' AS city, document->>'country' AS country
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'city' ILIKE 'Ahmedabad'
ORDER BY company_name""",
        ),
        (
            "Revenue by country",
            """SELECT c.document->>'country' AS country,
  COALESCE(SUM((i.document->>'grandtotal_in_usd')::numeric), 0) AS paid_revenue_usd
FROM public.companies c
JOIN public.invoices i ON i.document->>'company' = c.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
GROUP BY c.document->>'country'
ORDER BY paid_revenue_usd DESC""",
        ),
        (
            "Outreach contacts by region",
            """SELECT document->>'region' AS region, COUNT(*)::bigint AS contact_count
FROM public.outreaches
WHERE COALESCE((document->>'deleted')::boolean, false) = false
GROUP BY document->>'region'
ORDER BY contact_count DESC""",
        ),
    ],
    "status_pipeline": [
        (
            "Deals by stage",
            """SELECT document->>'stage' AS stage, COUNT(*)::bigint AS deal_count
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
GROUP BY document->>'stage'
ORDER BY deal_count DESC""",
        ),
        (
            "Closed won deals",
            """SELECT id, document->>'name' AS deal_name, document->>'stage' AS stage,
  (document->>'grand_total_in_usd')::numeric AS value_usd
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Won'""",
        ),
        (
            "Closed lost deals",
            """SELECT id, document->>'name' AS deal_name, document->>'stage' AS stage,
  document->>'closeDate' AS close_date
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Lost'""",
        ),
        (
            "Pending invoices",
            """SELECT id, document->>'invoice_number' AS invoice_number,
  document->>'payment_status' AS payment_status,
  (document->>'grandtotal_in_usd')::numeric AS amount_usd,
  document->>'due_date' AS due_date
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' IN ('draft', 'confirmed', 'partial_payment')
ORDER BY due_date ASC""",
        ),
        (
            "Pending tasks",
            """SELECT id, document->>'Task' AS task_title,
  document->>'status' AS status, document->>'priority' AS priority,
  document->>'due_date' AS due_date
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'status') = 'pending'
ORDER BY due_date ASC""",
        ),
    ],
    "join_examples": JOIN_HEAVY_EXAMPLES,
    "trends": [
        (
            "Monthly paid revenue trend",
            """SELECT date_trunc('month', (document->>'invoice_date')::timestamptz)::date AS month,
  COALESCE(SUM((document->>'grandtotal_in_usd')::numeric), 0) AS paid_revenue_usd
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' = 'paid'
GROUP BY month
ORDER BY month""",
        ),
        (
            "Monthly closed won deal trend",
            """SELECT date_trunc('month', (document->>'closeDate')::timestamptz)::date AS month,
  COUNT(*)::bigint AS closed_won_deals
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Won'
GROUP BY month
ORDER BY month""",
        ),
        (
            "Funnel conversion to closed won by owner",
            """SELECT document->>'owner' AS owner,
  COUNT(*)::bigint AS total_deals,
  COUNT(CASE WHEN document->>'stage' = 'Closed Won' THEN 1 END)::bigint AS won_deals,
  ROUND(COUNT(CASE WHEN document->>'stage' = 'Closed Won' THEN 1 END) * 100.0 / NULLIF(COUNT(*), 0), 2) AS win_rate_pct
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
GROUP BY document->>'owner'
ORDER BY win_rate_pct DESC NULLS LAST""",
        ),
    ],
}

GOLD_SQL_PAIRS: list[tuple[str, str]] = load_question_sql_examples()


def train_schema_layer(vn: Any) -> dict[str, Any]:
    """Train DDL/schema metadata."""
    columns_df, plan = load_ddl_from_postgres(vn)
    vn.train(plan=plan)
    return {"schema_plan_items": len(plan._plan), "schema_column_rows": len(columns_df)}


def train_documentation_layer(vn: Any, schema_graph: SchemaGraph | None = None) -> dict[str, Any]:
    """Train glossary, domain rules, enum mappings, curated schema notes, and join documentation."""
    count = 0
    for doc in load_documentation_strings(schema_graph=schema_graph):
        vn.train(documentation=doc)
        count += 1
    return {"documentation_items_trained": count}


def train_example_layer(vn: Any, pairs: list[tuple[str, str]] | None = None) -> int:
    """Train question-to-SQL pairs."""
    trained = 0
    for question, sql in pairs or GOLD_SQL_PAIRS:
        vn.train(question=question, sql=sql)
        trained += 1
    return trained


def train_gold_sql(vn: Any) -> int:
    """Compatibility wrapper for existing admin endpoint."""
    return train_example_layer(vn, GOLD_SQL_PAIRS)


def _chunk_text(text: str, max_chars: int = 7500) -> list[str]:
    text = text.strip()
    if not text:
        return []
    return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]


def train_query_rules_markdown(vn: Any, rules_path: str | Path | None = None) -> dict[str, Any]:
    """Chunk CHATBOT_QUERY_RULES.md into documentation training."""
    root = Path(__file__).resolve().parent
    path = Path(rules_path) if rules_path else root / "CHATBOT_QUERY_RULES.md"
    if not path.is_file():
        return {"rules_chunks": 0, "rules_error": f"file not found: {path}"}
    text = path.read_text(encoding="utf-8", errors="replace")
    trained = 0
    for section_index, section in enumerate(re.split(r"\n(?=## )", text)):
        section = section.strip()
        if len(section) < 60:
            continue
        for chunk_index, chunk in enumerate(_chunk_text(section)):
            vn.train(documentation=f"[CHATBOT_QUERY_RULES section {section_index} part {chunk_index}]\n{chunk}")
            trained += 1
    return {"rules_chunks": trained, "rules_source": str(path)}


def train_all_layers(vn: Any, include_schema: bool = True, schema_graph: SchemaGraph | None = None) -> dict[str, Any]:
    """
    Train schema, documentation, and curated examples as explicit layers.

    Set include_schema=False when the caller already trained schema through a
    custom path and only wants semantic/examples layers.
    """
    stats: dict[str, Any] = {"errors": []}
    if include_schema:
        try:
            stats.update(train_schema_layer(vn))
        except Exception as exc:
            stats["errors"].append(f"schema layer failed: {exc}")

    try:
        stats.update(train_documentation_layer(vn, schema_graph=schema_graph))
    except Exception as exc:
        stats["errors"].append(f"documentation layer failed: {exc}")

    try:
        stats["question_sql_examples_trained"] = train_example_layer(vn)
        stats["example_categories"] = sorted(TRAINING_EXAMPLES)
    except Exception as exc:
        stats["errors"].append(f"example layer failed: {exc}")

    try:
        rules_result = train_query_rules_markdown(vn)
        stats.update(rules_result)
    except Exception as exc:
        stats["errors"].append(f"rules markdown failed: {exc}")

    return stats
