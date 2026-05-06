"""
intent_parser.py — Natural Language Understanding layer for Flowvise.

Extracts structured intent (time filters, entity names, metric types, status values)
from free-form user questions BEFORE SQL generation.

This solves the core problem where the LLM or deterministic rules ignore
parameters embedded in natural language:
  "total revenue of january"         → month=1, intent=revenue
  "deals closed in Q2"               → quarter=2, intent=deals_closed
  "invoices from last week"          → relative=last_week, intent=invoices
  "show me pending tasks for Alice"  → entity=Alice, status=pending, intent=tasks
  "FY2025 sales performance"         → fy_start=2024-04-01, fy_end=2025-03-31

Usage:
    from intent_parser import parse_intent, sql_date_filter

    parsed = parse_intent("total revenue of january")
    # parsed.time_filter.month = 1
    # parsed.time_filter.year = 2025  (current year assumed)
    # parsed.intent_class = 'revenue'

    date_clause = sql_date_filter(parsed.time_filter, field="document->>'invoice_date'")
    # → "AND EXTRACT(MONTH FROM ...) = 1 AND EXTRACT(YEAR FROM ...) = 2025"
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Optional

# ---------------------------------------------------------------------------
# Month / quarter vocabulary
# ---------------------------------------------------------------------------

MONTH_MAP: dict[str, int] = {
    "january": 1,  "jan": 1,
    "february": 2, "feb": 2,
    "march": 3,    "mar": 3,
    "april": 4,    "apr": 4,
    "may": 5,
    "june": 6,     "jun": 6,
    "july": 7,     "jul": 7,
    "august": 8,   "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

MONTH_NAME: dict[int, str] = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}

QUARTER_MONTH_START = {1: 1, 2: 4, 3: 7, 4: 10}
QUARTER_MONTH_END   = {1: 3, 2: 6, 3: 9, 4: 12}

# Indian financial year quarters (Apr–Mar)
INDIA_FY_QUARTER_START = {1: 4, 2: 7, 3: 10, 4: 1}
INDIA_FY_QUARTER_END   = {1: 6, 2: 9, 3: 12, 4: 3}


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class TimeFilter:
    """Represents an extracted temporal constraint."""
    filter_type: str           # month | quarter | year | week | range | today |
                                # relative_month | relative_week | financial_year | financial_quarter
    month: Optional[int] = None
    year: Optional[int] = None
    quarter: Optional[int] = None
    start_date: Optional[str] = None   # ISO YYYY-MM-DD
    end_date: Optional[str] = None     # ISO YYYY-MM-DD
    relative: Optional[str] = None     # this_week | last_week | this_month | last_month | this_year | last_year | this_quarter | last_quarter
    description: str = ""              # Human-readable description for prompt injection


@dataclass
class ParsedIntent:
    """Full structured intent extracted from a natural language question."""
    raw_question: str

    # What the user fundamentally wants
    intent_class: Optional[str] = None  # revenue | deals | invoices | contacts |
                                         # tasks | meetings | targets | leads | sales_orders |
                                         # companies | products | outreach | analytics | unknown

    # Temporal context
    time_filter: Optional[TimeFilter] = None

    # Entity / filter values extracted from the question
    entity_name: Optional[str] = None        # company/contact/user name after lookup keywords
    status_filter: Optional[str] = None      # deal stage, invoice status, task status
    metric: Optional[str] = None             # revenue | count | list | top_n | summary
    top_n: Optional[int] = None              # for "top 10 customers" → 10
    region: Optional[str] = None
    source: Optional[str] = None
    job_title: Optional[str] = None
    owner_name: Optional[str] = None
    technology: Optional[str] = None

    # Enriched question to pass to LLM — adds explicit dates/context
    enriched_question: Optional[str] = None

    # True when the question contains an unresolved ambiguous term
    is_ambiguous: bool = False
    ambiguity_note: str = ""


# ---------------------------------------------------------------------------
# Core parser
# ---------------------------------------------------------------------------

def _current_year() -> int:
    return datetime.utcnow().year


def _normalize(text: str) -> str:
    return " ".join(text.lower().split())


def _extract_year(q: str) -> Optional[int]:
    m = re.search(r"\b(20\d{2})\b", q)
    return int(m.group(1)) if m else None


def _extract_month(q: str) -> Optional[int]:
    for name, num in MONTH_MAP.items():
        if re.search(rf"\b{re.escape(name)}\b", q):
            return num
    return None


def _extract_quarter(q: str) -> Optional[int]:
    m = re.search(r"\bq([1-4])\b", q)
    return int(m.group(1)) if m else None


def _extract_top_n(q: str) -> Optional[int]:
    m = re.search(r"\btop\s+(\d+)\b", q)
    return int(m.group(1)) if m else None


def _extract_financial_year(q: str) -> Optional[tuple[str, str]]:
    """Return (start_date, end_date) for Indian FY if detected."""
    # Explicit FY year e.g. FY2025, FY 2025, financial year 2025
    m = re.search(r"\bfy\s*(\d{4})\b", q)
    if m:
        fy = int(m.group(1))
        return f"{fy-1}-04-01", f"{fy}-03-31"
    # "this financial year" / "current financial year"
    if re.search(r"\b(this|current)\s+financial\s+year\b", q):
        today = date.today()
        if today.month >= 4:
            return f"{today.year}-04-01", f"{today.year+1}-03-31"
        else:
            return f"{today.year-1}-04-01", f"{today.year}-03-31"
    # "last financial year"
    if re.search(r"\blast\s+financial\s+year\b", q):
        today = date.today()
        if today.month >= 4:
            return f"{today.year-1}-04-01", f"{today.year}-04-01"
        else:
            return f"{today.year-2}-04-01", f"{today.year-1}-04-01"
    return None


def _extract_time_filter(q: str) -> Optional[TimeFilter]:
    today = date.today()
    cy = today.year

    # --- Explicit relative keywords (check before month/year extraction) ---

    if re.search(r"\btoday\b", q):
        return TimeFilter(
            filter_type="today",
            start_date=today.isoformat(),
            end_date=today.isoformat(),
            description="today",
        )

    if re.search(r"\byesterday\b", q):
        yd = (today - timedelta(days=1)).isoformat()
        return TimeFilter(filter_type="today", start_date=yd, end_date=yd, description="yesterday")

    if re.search(r"\bthis\s+week\b", q):
        monday = today - timedelta(days=today.weekday())
        sunday = monday + timedelta(days=6)
        return TimeFilter(
            filter_type="relative",
            relative="this_week",
            start_date=monday.isoformat(),
            end_date=sunday.isoformat(),
            description="this week",
        )

    if re.search(r"\blast\s+week\b", q):
        monday = today - timedelta(days=today.weekday() + 7)
        sunday = monday + timedelta(days=6)
        return TimeFilter(
            filter_type="relative",
            relative="last_week",
            start_date=monday.isoformat(),
            end_date=sunday.isoformat(),
            description="last week",
        )

    if re.search(r"\bthis\s+month\b", q):
        start = today.replace(day=1)
        # last day = first day of next month minus 1
        if today.month == 12:
            end = date(today.year + 1, 1, 1) - timedelta(days=1)
        else:
            end = date(today.year, today.month + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="relative",
            relative="this_month",
            month=today.month,
            year=today.year,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            description=f"this month ({MONTH_NAME[today.month]} {today.year})",
        )

    if re.search(r"\blast\s+month\b", q):
        if today.month == 1:
            lm_year, lm_month = today.year - 1, 12
        else:
            lm_year, lm_month = today.year, today.month - 1
        if lm_month == 12:
            lm_end_year, lm_end_month = lm_year + 1, 1
        else:
            lm_end_year, lm_end_month = lm_year, lm_month + 1
        start = date(lm_year, lm_month, 1)
        end = date(lm_end_year, lm_end_month, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="relative",
            relative="last_month",
            month=lm_month,
            year=lm_year,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            description=f"last month ({MONTH_NAME[lm_month]} {lm_year})",
        )

    if re.search(r"\bthis\s+year\b", q):
        return TimeFilter(
            filter_type="year",
            relative="this_year",
            year=cy,
            start_date=f"{cy}-01-01",
            end_date=f"{cy}-12-31",
            description=f"this year ({cy})",
        )

    if re.search(r"\blast\s+year\b", q):
        ly = cy - 1
        return TimeFilter(
            filter_type="year",
            relative="last_year",
            year=ly,
            start_date=f"{ly}-01-01",
            end_date=f"{ly}-12-31",
            description=f"last year ({ly})",
        )

    if re.search(r"\bthis\s+quarter\b", q):
        qnum = (today.month - 1) // 3 + 1
        qs = QUARTER_MONTH_START[qnum]
        qe = QUARTER_MONTH_END[qnum]
        if qe == 12:
            end = date(cy, 12, 31)
        else:
            end = date(cy, qe + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="quarter",
            quarter=qnum,
            year=cy,
            start_date=date(cy, qs, 1).isoformat(),
            end_date=end.isoformat(),
            description=f"this quarter (Q{qnum} {cy})",
        )

    if re.search(r"\blast\s+quarter\b", q):
        qnum = (today.month - 1) // 3 + 1
        pq = qnum - 1 if qnum > 1 else 4
        py = cy if qnum > 1 else cy - 1
        qs = QUARTER_MONTH_START[pq]
        qe = QUARTER_MONTH_END[pq]
        if qe == 12:
            end = date(py, 12, 31)
        else:
            end = date(py, qe + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="quarter",
            quarter=pq,
            year=py,
            start_date=date(py, qs, 1).isoformat(),
            end_date=end.isoformat(),
            description=f"last quarter (Q{pq} {py})",
        )

    if re.search(r"\blast\s+6\s+months?\b", q):
        start = (today - timedelta(days=182)).replace(day=1)
        return TimeFilter(
            filter_type="range",
            start_date=start.isoformat(),
            end_date=today.isoformat(),
            description="last 6 months",
        )

    if re.search(r"\blast\s+(\d+)\s+days?\b", q):
        m = re.search(r"\blast\s+(\d+)\s+days?\b", q)
        n = int(m.group(1))
        start = (today - timedelta(days=n)).isoformat()
        return TimeFilter(
            filter_type="range",
            start_date=start,
            end_date=today.isoformat(),
            description=f"last {n} days",
        )

    # --- Financial year (Indian) ---
    fy = _extract_financial_year(q)
    if fy:
        # Extract label from q
        m = re.search(r"\bfy\s*(\d{4})\b", q)
        label = f"FY{m.group(1)}" if m else "this financial year"
        return TimeFilter(
            filter_type="financial_year",
            start_date=fy[0],
            end_date=fy[1],
            description=label,
        )

    # --- Calendar quarter  e.g. "Q2 2024" or just "Q3" ---
    qn = _extract_quarter(q)
    if qn:
        yr = _extract_year(q) or cy
        qs = QUARTER_MONTH_START[qn]
        qe = QUARTER_MONTH_END[qn]
        if qe == 12:
            end = date(yr, 12, 31)
        else:
            end = date(yr, qe + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="quarter",
            quarter=qn,
            year=yr,
            start_date=date(yr, qs, 1).isoformat(),
            end_date=end.isoformat(),
            description=f"Q{qn} {yr}",
        )

    # --- Named month e.g. "in january" / "of march" / "for august 2024" ---
    month_num = _extract_month(q)
    if month_num:
        yr = _extract_year(q) or cy
        if month_num == 12:
            end = date(yr, 12, 31)
        else:
            end = date(yr, month_num + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="month",
            month=month_num,
            year=yr,
            start_date=date(yr, month_num, 1).isoformat(),
            end_date=end.isoformat(),
            description=f"{MONTH_NAME[month_num]} {yr}",
        )

    # --- Bare year e.g. "revenue 2024" ---
    yr = _extract_year(q)
    if yr:
        return TimeFilter(
            filter_type="year",
            year=yr,
            start_date=f"{yr}-01-01",
            end_date=f"{yr}-12-31",
            description=str(yr),
        )

    return None


def _extract_intent_class(q: str) -> str:
    """Classify the primary domain intent from the question."""
    if re.search(r"\b(revenue|collection|turnover|income|billing|earnings)\b", q):
        return "revenue"
    if re.search(r"\b(invoice|invoices|billing document)\b", q):
        return "invoices"
    if re.search(r"\b(sales order|so\d{5}|sales number|so number)\b", q):
        return "sales_orders"
    if re.search(r"\b(deal|deals|pipeline|opportunity|opportunities)\b", q):
        return "deals"
    if re.search(r"\b(contact|contacts)\b", q):
        return "contacts"
    if re.search(r"\b(company|companies|account|accounts|customer|customers)\b", q):
        return "companies"
    if re.search(r"\b(task|tasks|follow.?up|followup)\b", q):
        return "tasks"
    if re.search(r"\b(meeting|meetings)\b", q):
        return "meetings"
    if re.search(r"\b(target|targets|performance|achieved|score|growth potential)\b", q):
        return "targets"
    if re.search(r"\b(lead|leads|prospect|prospects)\b", q):
        return "leads"
    if re.search(r"\b(outreach|dataset|csv|touches)\b", q):
        return "outreach"
    if re.search(r"\b(product|products|technology|technologies)\b", q):
        return "products"
    return "unknown"


def _extract_metric(q: str) -> Optional[str]:
    if re.search(r"\b(total|sum|amount|value|revenue|collection)\b", q):
        return "total"
    if re.search(r"\b(count|how many|number of|how much)\b", q):
        return "count"
    if re.search(r"\btop\s+\d+\b", q):
        return "top_n"
    if re.search(r"\b(list|show|get|give|display|details?)\b", q):
        return "list"
    if re.search(r"\b(summary|overview|breakdown|analysis)\b", q):
        return "summary"
    return None


def _extract_status(q: str) -> Optional[str]:
    """Extract status/stage value if present in the question."""
    # Deal stages
    if re.search(r"\bclosed\s+won\b", q):
        return "Closed Won"
    if re.search(r"\bclosed\s+lost\b", q):
        return "Closed Lost"
    if re.search(r"\bnegotiation\b", q):
        return "Negotiation"
    if re.search(r"\bquotation\s+sent\b|\bquote\s+sent\b", q):
        return "Quotation Sent"
    if re.search(r"\banalysis.*quoted\b|\bto\s+be\s+quoted\b", q):
        return "Analysis - To be Quoted"
    # Invoice statuses
    if re.search(r"\bpaid\b", q) and re.search(r"\binvoice\b", q):
        return "paid"
    if re.search(r"\bdraft\b", q):
        return "draft"
    if re.search(r"\bconfirmed\b", q):
        return "confirmed"
    if re.search(r"\bcancelled\b", q):
        return "cancelled"
    if re.search(r"\bpartial\b", q):
        return "partial_payment"
    if re.search(r"\bpending\b", q) and re.search(r"\binvoice\b", q):
        return "pending"
    # Task status
    if re.search(r"\bpending\b", q) and re.search(r"\btask\b", q):
        return "Pending"
    if re.search(r"\bcompleted?\b", q) and re.search(r"\btask\b", q):
        return "Completed"
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_intent(question: str) -> ParsedIntent:
    """
    Extract structured intent from a natural language question.

    Returns a ParsedIntent with time_filter, intent_class, entity references,
    and an enriched_question suitable for injecting into LLM prompts.
    """
    q = _normalize(question)
    pi = ParsedIntent(raw_question=question)

    pi.intent_class = _extract_intent_class(q)
    pi.time_filter = _extract_time_filter(q)
    pi.metric = _extract_metric(q)
    pi.top_n = _extract_top_n(q)
    pi.status_filter = _extract_status(q)

    # Build enriched question for LLM fallback
    enrichments: list[str] = []
    if pi.time_filter:
        enrichments.append(f"[Time period: {pi.time_filter.description}]")
        if pi.time_filter.start_date:
            enrichments.append(
                f"[Date range: {pi.time_filter.start_date} to {pi.time_filter.end_date}]"
            )
    if pi.status_filter:
        enrichments.append(f"[Status filter: {pi.status_filter}]")
    if pi.top_n:
        enrichments.append(f"[Top N: {pi.top_n}]")

    if enrichments:
        pi.enriched_question = question + "\n\nExtracted context:\n" + "\n".join(enrichments)
    else:
        pi.enriched_question = question

    return pi


def sql_date_filter(
    tf: Optional[TimeFilter],
    field: str,
    cast: str = "date",
    indent: str = "  ",
) -> str:
    """
    Build a PostgreSQL WHERE clause fragment for a time filter.

    Args:
        tf:     TimeFilter extracted by parse_intent().
        field:  JSONB path expression, e.g. "document->>'invoice_date'".
        cast:   PostgreSQL cast: 'date' or 'timestamptz'.
        indent: Leading whitespace for multi-line output.

    Returns:
        A SQL string beginning with 'AND' ready to append to a WHERE clause.
        Returns '' if tf is None.

    Examples:
        sql_date_filter(tf, "document->>'invoice_date'")
        → "AND (document->>'invoice_date')::date BETWEEN '2025-01-01' AND '2025-01-31'"
    """
    if tf is None:
        return ""

    cast_expr = f"({field})::{cast}"

    if tf.filter_type in ("month", "quarter", "year", "financial_year", "range", "today"):
        if tf.start_date and tf.end_date:
            return f"{indent}AND {cast_expr} BETWEEN '{tf.start_date}' AND '{tf.end_date}'"

    if tf.filter_type == "relative":
        if tf.start_date and tf.end_date:
            return f"{indent}AND {cast_expr} BETWEEN '{tf.start_date}' AND '{tf.end_date}'"

    # Fallback: individual month/year extraction
    parts: list[str] = []
    if tf.month:
        parts.append(f"{indent}AND EXTRACT(MONTH FROM {cast_expr}) = {tf.month}")
    if tf.year:
        parts.append(f"{indent}AND EXTRACT(YEAR FROM {cast_expr}) = {tf.year}")
    return "\n".join(parts)


def human_time_description(tf: Optional[TimeFilter]) -> str:
    """Return a short human-readable label for the time filter."""
    if tf is None:
        return "all time"
    return tf.description or "specified period"
