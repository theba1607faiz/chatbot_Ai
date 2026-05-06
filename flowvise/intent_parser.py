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

SEMANTIC EXPANSION LAYER (v2):
  The parser now detects unmapped / colloquial business terms and rewrites them
  to their real database equivalents BEFORE SQL generation.  This prevents the
  LLM from producing queries that return 0 rows simply because the user used
  natural language that does not literally match an enum value.

  Examples:
    "unpaid invoices"      → payment_status IN ('draft','confirmed','partial_payment')
    "outstanding invoices" → payment_status IN ('draft','confirmed','partial_payment')
    "overdue invoices"     → pending invoices where due_date < TODAY
    "won deals"            → stage = 'Closed Won'
    "lost deals"           → stage = 'Closed Lost'
    "open/active deals"    → dealWonAt IS NULL AND dealLostAt IS NULL
    "new leads"            → publicleads or leadStatus='Intrested'
    "converted leads"      → leadStatus='Converted to Deal'
    "cancelled orders"     → sales.status = 'cancelled'
    "not interested leads" → leadStatus='Lost'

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
# ╔══════════════════════════════════════════════════════════════════════╗
# ║           SEMANTIC EXPANSION LAYER — core of v2 enhancement         ║
# ╚══════════════════════════════════════════════════════════════════════╝
#
# Maps every colloquial / synonym term a user might say to the real
# database constraint that should be applied.
#
# Structure:
#   key   → canonical internal name for this expansion
#   value:
#     patterns        → list of regex patterns that trigger this rule
#     sql_hint        → the actual SQL fragment to inject into LLM context
#     status_values   → machine-readable resolved enum values (for _extract_status)
#     note_to_llm     → plain-English clarification injected into enriched_question
#     intent_override → optionally force intent_class to this value
#     context_needed  → list of intents this expansion only applies to (None = always)
#     overdue_flag    → True when the expansion also requires a date < TODAY check
# ---------------------------------------------------------------------------

SEMANTIC_EXPANSIONS: list[dict] = [

    # ── INVOICE STATUS ALIASES ──────────────────────────────────────────
    {
        "key": "unpaid_invoices",
        "patterns": [r"\bunpaid\b"],
        "context_needed": ["invoices", "revenue", None],
        "status_values": ["draft", "confirmed", "partial_payment"],
        "sql_hint": (
            "document->>'payment_status' IN ('draft','confirmed','partial_payment')"
        ),
        "note_to_llm": (
            "The user said 'unpaid'. In this database there is NO 'unpaid' status. "
            "Unpaid invoices are those with payment_status IN ('draft','confirmed','partial_payment'). "
            "Do NOT filter payment_status = 'unpaid' — that field value does not exist and returns 0 rows."
        ),
    },
    {
        "key": "outstanding_invoices",
        "patterns": [r"\boutstanding\b"],
        "context_needed": ["invoices", "revenue", None],
        "status_values": ["draft", "confirmed", "partial_payment"],
        "sql_hint": (
            "document->>'payment_status' IN ('draft','confirmed','partial_payment')"
        ),
        "note_to_llm": (
            "The user said 'outstanding'. Outstanding invoices = payment_status IN "
            "('draft','confirmed','partial_payment'). These are invoices not yet fully paid."
        ),
    },
    {
        "key": "overdue_invoices",
        "patterns": [r"\boverdue\b"],
        "context_needed": ["invoices", "revenue", None],
        "status_values": ["draft", "confirmed", "partial_payment"],
        "overdue_flag": True,
        "sql_hint": (
            "document->>'payment_status' IN ('draft','confirmed','partial_payment') "
            "AND (document->>'due_date')::date < CURRENT_DATE"
        ),
        "note_to_llm": (
            "The user said 'overdue'. Overdue invoices = pending invoices "
            "(payment_status IN ('draft','confirmed','partial_payment')) "
            "where due_date < TODAY. Apply BOTH the status filter AND the date condition."
        ),
    },
    {
        "key": "pending_invoices",
        "patterns": [r"\bpending\s+invoice", r"\binvoice.*\bpending\b"],
        "context_needed": ["invoices"],
        "status_values": ["draft", "confirmed", "partial_payment"],
        "sql_hint": (
            "document->>'payment_status' IN ('draft','confirmed','partial_payment')"
        ),
        "note_to_llm": (
            "'Pending invoice' = payment_status IN ('draft','confirmed','partial_payment'). "
            "RULE 32 in the query rules file."
        ),
    },
    {
        "key": "partially_paid_invoices",
        "patterns": [r"\bpartially\s+paid\b", r"\bpart\s+paid\b", r"\bpart-paid\b"],
        "context_needed": ["invoices"],
        "status_values": ["partial_payment"],
        "sql_hint": "document->>'payment_status' = 'partial_payment'",
        "note_to_llm": (
            "'Partially paid' = payment_status = 'partial_payment'. "
            "There is no 'part_paid' value; use 'partial_payment' exactly."
        ),
    },
    {
        "key": "voided_invoices",
        "patterns": [r"\bvoided?\b", r"\bnull(ified|ify)?\b"],
        "context_needed": ["invoices"],
        "status_values": ["cancelled"],
        "sql_hint": "document->>'payment_status' = 'cancelled'",
        "note_to_llm": (
            "'Voided' or 'nullified' invoice = payment_status = 'cancelled'."
        ),
    },
    {
        "key": "not_paid_invoices",
        "patterns": [r"\bnot\s+paid\b", r"\bhaven'?t\s+paid\b", r"\bdue\s+invoices?\b"],
        "context_needed": ["invoices", "revenue", None],
        "status_values": ["draft", "confirmed", "partial_payment"],
        "sql_hint": (
            "document->>'payment_status' IN ('draft','confirmed','partial_payment')"
        ),
        "note_to_llm": (
            "'Not paid' or 'due invoices' = payment_status IN ('draft','confirmed','partial_payment'). "
            "There is no literal 'not paid' enum — use this IN clause."
        ),
    },

    # ── DEAL STAGE ALIASES ──────────────────────────────────────────────
    {
        "key": "won_deals",
        "patterns": [r"\bwon\s+deals?\b", r"\bdeals?\s+won\b", r"\bclosed\s+won\b"],
        "context_needed": ["deals"],
        "status_values": ["Closed Won"],
        "sql_hint": "document->>'stage' = 'Closed Won'",
        "note_to_llm": (
            "Won deals = stage = 'Closed Won' (Title Case, exact). "
            "Do NOT use 'won', 'Won', or 'closed_won'."
        ),
    },
    {
        "key": "lost_deals",
        "patterns": [r"\blost\s+deals?\b", r"\bdeals?\s+lost\b", r"\bclosed\s+lost\b"],
        "context_needed": ["deals"],
        "status_values": ["Closed Lost"],
        "sql_hint": "document->>'stage' = 'Closed Lost'",
        "note_to_llm": (
            "Lost deals = stage = 'Closed Lost' (Title Case, exact)."
        ),
    },
    {
        "key": "open_deals",
        "patterns": [r"\bopen\s+deals?\b", r"\bactive\s+deals?\b", r"\bin.progress\s+deals?\b",
                     r"\bdeals?\s+in\s+progress\b", r"\bongoing\s+deals?\b"],
        "context_needed": ["deals"],
        "status_values": [],
        "sql_hint": (
            "(document->>'dealWonAt' IS NULL OR document->>'dealWonAt' = '') "
            "AND (document->>'dealLostAt' IS NULL OR document->>'dealLostAt' = '') "
            "AND document->>'stage' NOT IN ('Closed Won','Closed Lost')"
        ),
        "note_to_llm": (
            "Open / active deals = dealWonAt is null/empty AND dealLostAt is null/empty "
            "AND stage NOT IN ('Closed Won','Closed Lost'). RULE 04."
        ),
    },
    {
        "key": "stuck_deals",
        "patterns": [r"\bstuck\s+deals?\b", r"\bstale\s+deals?\b", r"\bno.?movement\s+deals?\b"],
        "context_needed": ["deals"],
        "status_values": [],
        "sql_hint": (
            "(document->>'dealWonAt' IS NULL OR document->>'dealWonAt' = '') "
            "AND (document->>'dealLostAt' IS NULL OR document->>'dealLostAt' = '') "
            "AND updated_at < NOW() - INTERVAL '7 days'"
        ),
        "note_to_llm": (
            "Stuck deals = open deals where updated_at < NOW() - 7 days. RULE 24."
        ),
    },
    {
        "key": "proposal_deals",
        "patterns": [r"\bproposal\s+stage\b", r"\bin\s+proposal\b", r"\bproposed\s+deals?\b"],
        "context_needed": ["deals"],
        "status_values": ["Quotation Sent", "Negotiation", "Analysis - To be Quoted"],
        "sql_hint": (
            "document->>'stage' IN ('Quotation Sent','Negotiation','Analysis - To be Quoted')"
        ),
        "note_to_llm": (
            "'Proposal' stage maps to Quotation Sent, Negotiation, or Analysis - To be Quoted."
        ),
    },

    # ── LEAD STATUS ALIASES ─────────────────────────────────────────────
    {
        "key": "converted_leads",
        "patterns": [r"\bconverted\s+leads?\b", r"\bleads?\s+converted\b"],
        "context_needed": ["leads", "companies"],
        "status_values": ["Converted to Deal"],
        "sql_hint": "document->>'leadStatus' = 'Converted to Deal'",
        "note_to_llm": (
            "Converted leads = leadStatus = 'Converted to Deal' (exact case)."
        ),
    },
    {
        "key": "new_leads",
        "patterns": [r"\bnew\s+leads?\b", r"\bfresh\s+leads?\b"],
        "context_needed": ["leads"],
        "status_values": ["Intrested"],
        "sql_hint": "document->>'leadStatus' IN ('Intrested','Interested')",
        "note_to_llm": (
            "New/fresh leads = leadStatus = 'Intrested' (note legacy typo — stored as 'Intrested', "
            "not 'Interested'). RULE 13."
        ),
    },
    {
        "key": "lost_leads",
        "patterns": [r"\blost\s+leads?\b", r"\bleads?\s+lost\b", r"\bnot\s+interested\s+leads?\b",
                     r"\buninterested\s+leads?\b"],
        "context_needed": ["leads"],
        "status_values": ["Lost"],
        "sql_hint": "document->>'leadStatus' = 'Lost'",
        "note_to_llm": (
            "Lost / not-interested leads = leadStatus = 'Lost'."
        ),
    },
    {
        "key": "nurturing_leads",
        "patterns": [r"\bnurturing\s+leads?\b", r"\bleads?\s+(in\s+)?nurturing\b",
                     r"\bwarm\s+leads?\b"],
        "context_needed": ["leads"],
        "status_values": ["Nurturing"],
        "sql_hint": "document->>'leadStatus' = 'Nurturing'",
        "note_to_llm": (
            "Nurturing / warm leads = leadStatus = 'Nurturing'."
        ),
    },

    # ── SALES ORDER STATUS ALIASES ──────────────────────────────────────
    {
        "key": "cancelled_orders",
        "patterns": [r"\bcancell?ed\s+(sales\s+)?orders?\b",
                     r"\b(sales\s+)?orders?\s+cancell?ed\b"],
        "context_needed": ["sales_orders"],
        "status_values": ["cancelled"],
        "sql_hint": "document->>'status' = 'cancelled'",
        "note_to_llm": (
            "Cancelled sales orders = status = 'cancelled' (lowercase)."
        ),
    },
    {
        "key": "confirmed_orders",
        "patterns": [r"\bconfirmed\s+(sales\s+)?orders?\b",
                     r"\b(sales\s+)?orders?\s+confirmed\b"],
        "context_needed": ["sales_orders"],
        "status_values": ["confirmed"],
        "sql_hint": "document->>'status' = 'confirmed'",
        "note_to_llm": (
            "Confirmed sales orders = status = 'confirmed' (lowercase)."
        ),
    },

    # ── TASK STATUS ALIASES ─────────────────────────────────────────────
    {
        "key": "open_tasks",
        "patterns": [r"\bopen\s+tasks?\b", r"\bincomplete\s+tasks?\b",
                     r"\bunfinished\s+tasks?\b", r"\bnot\s+done\s+tasks?\b"],
        "context_needed": ["tasks"],
        "status_values": ["Pending"],
        "sql_hint": "document->>'status' = 'Pending'",
        "note_to_llm": (
            "Open / incomplete tasks = status = 'Pending'. "
            "Task status values are only 'Pending' or 'Completed'. RULE 18."
        ),
    },
    {
        "key": "done_tasks",
        "patterns": [r"\bdone\s+tasks?\b", r"\bfinished\s+tasks?\b",
                     r"\bclos(ed|ing)\s+tasks?\b", r"\btasks?\s+(that are\s+)?done\b"],
        "context_needed": ["tasks"],
        "status_values": ["Completed"],
        "sql_hint": "document->>'status' = 'Completed'",
        "note_to_llm": (
            "Done / finished / closed tasks = status = 'Completed'. RULE 18."
        ),
    },

    # ── COMPANY / CUSTOMER TYPE ALIASES ─────────────────────────────────
    {
        "key": "prospect_companies",
        "patterns": [r"\bprospects?\b(?!\s+lead)", r"\bpotential\s+customers?\b"],
        "context_needed": ["companies"],
        "status_values": ["Prospect"],
        "sql_hint": "document->>'type' = 'Prospect'",
        "note_to_llm": (
            "Prospect companies = type = 'Prospect'. "
            "Company type values: Prospect, Partner, Reseller, Vendor, Other. RULE 17."
        ),
    },
    {
        "key": "won_customers",
        "patterns": [r"\bwon\s+customers?\b", r"\bconverted\s+customers?\b",
                     r"\bactual\s+customers?\b"],
        "context_needed": ["companies"],
        "status_values": [],
        "sql_hint": (
            "document->>'leadWonAt' IS NOT NULL AND document->>'leadWonAt' != ''"
        ),
        "note_to_llm": (
            "Won / converted customers = companies where leadWonAt is set (not null/empty). RULE 11."
        ),
    },

    # ── OUTREACH STATUS ALIASES ─────────────────────────────────────────
    {
        "key": "not_contacted_outreach",
        "patterns": [r"\bnot\s+contacted\b", r"\buncontacted\b"],
        "context_needed": ["outreach"],
        "status_values": ["Not Contacted"],
        "sql_hint": "document->>'status' = 'Not Contacted'",
        "note_to_llm": (
            "Not contacted outreach = status = 'Not Contacted' (exact). RULE 15."
        ),
    },
    {
        "key": "converted_outreach",
        "patterns": [r"\bconverted\s+outreach\b", r"\boutreach.*converted\b"],
        "context_needed": ["outreach"],
        "status_values": ["Converted to Deal"],
        "sql_hint": "document->>'status' = 'Converted to Deal'",
        "note_to_llm": (
            "Converted outreach = status = 'Converted to Deal'. RULE 15."
        ),
    },

    # ── REVENUE / FINANCIAL ALIASES ──────────────────────────────────────
    {
        "key": "unpaid_revenue",
        "patterns": [r"\bunpaid\s+revenue\b", r"\bunpaid\s+amount\b",
                     r"\bunpaid\s+balance\b", r"\bunpaid\s+total\b"],
        "context_needed": ["invoices", "revenue", None],
        "status_values": ["draft", "confirmed", "partial_payment"],
        "sql_hint": (
            "document->>'payment_status' IN ('draft','confirmed','partial_payment')"
        ),
        "note_to_llm": (
            "Unpaid revenue / unpaid balance = sum of grandtotal_in_usd for invoices where "
            "payment_status IN ('draft','confirmed','partial_payment'). "
            "Do NOT use payment_status = 'unpaid' — that value does not exist."
        ),
    },
    {
        "key": "collected_revenue",
        "patterns": [r"\bcollected\b", r"\bactual\s+revenue\b", r"\brealized\s+revenue\b",
                     r"\bcash\s+collected\b"],
        "context_needed": ["revenue", "invoices"],
        "status_values": ["paid"],
        "sql_hint": "document->>'payment_status' = 'paid'",
        "note_to_llm": (
            "Collected / realized / actual revenue = paid invoices (payment_status = 'paid'). "
            "Use grandtotal_in_usd for USD amounts."
        ),
    },
]

# Pre-compile patterns once at import time for speed
for _exp in SEMANTIC_EXPANSIONS:
    _exp["_compiled"] = [re.compile(p, re.IGNORECASE) for p in _exp["patterns"]]


# ---------------------------------------------------------------------------
# Semantic expansion public functions
# ---------------------------------------------------------------------------

def detect_semantic_expansions(question: str, intent_class: str | None = None) -> list[dict]:
    """
    Return all SEMANTIC_EXPANSIONS that match the user question.

    Only returns expansions whose context_needed is compatible with the
    detected intent_class (or is None, meaning universal).
    """
    q = question.lower()
    matched: list[dict] = []
    for exp in SEMANTIC_EXPANSIONS:
        ctx = exp.get("context_needed")
        if ctx and intent_class and intent_class not in ctx and None not in ctx:
            continue
        if any(p.search(q) for p in exp["_compiled"]):
            matched.append(exp)
    return matched


def build_expansion_note(expansions: list[dict]) -> str:
    """Build a plain-English enrichment block to inject into the LLM prompt."""
    if not expansions:
        return ""
    lines = [
        "\n\n[SEMANTIC EXPANSION — read carefully before writing SQL]",
        "The user's question contains terms that do NOT literally exist as enum values in the database.",
        "Use the following mappings EXACTLY when generating SQL. Do NOT use the user's original words as filter values.",
    ]
    for exp in expansions:
        lines.append(f"\n• Expansion: {exp['key']}")
        lines.append(f"  SQL constraint: {exp['sql_hint']}")
        lines.append(f"  Reason: {exp['note_to_llm']}")
    lines.append("\nApply all constraints above in the WHERE clause.")
    return "\n".join(lines)


def resolve_status_from_expansions(expansions: list[dict]) -> str | None:
    """
    Return the first concrete status string from matched expansions.
    Returns the first single value (for backward compat with status_filter field).
    """
    for exp in expansions:
        vals = exp.get("status_values", [])
        if vals and isinstance(vals, list) and len(vals) == 1:
            return vals[0]
        elif vals and isinstance(vals, list):
            return vals[0]  # first value as primary
    return None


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

    # Enriched question to pass to LLM — adds explicit dates/context + semantic expansions
    enriched_question: Optional[str] = None

    # True when the question contains an unresolved ambiguous term
    is_ambiguous: bool = False
    ambiguity_note: str = ""

    # NEW in v2: semantic expansion results
    semantic_expansions: list[dict] = field(default_factory=list)
    expansion_sql_hints: list[str] = field(default_factory=list)  # ready-to-use SQL fragments


# ---------------------------------------------------------------------------
# Core parser helpers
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
        start = date(lm_year, lm_month, 1)
        if lm_month == 12:
            end = date(lm_year, 12, 31)
        else:
            end = date(lm_year, lm_month + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="relative",
            relative="last_month",
            month=lm_month,
            year=lm_year,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            description=f"last month ({MONTH_NAME[lm_month]} {lm_year})",
        )

    if re.search(r"\bthis\s+quarter\b", q):
        current_q = (today.month - 1) // 3 + 1
        qs = QUARTER_MONTH_START[current_q]
        qe = QUARTER_MONTH_END[current_q]
        if qe == 12:
            end = date(cy, 12, 31)
        else:
            end = date(cy, qe + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="quarter",
            quarter=current_q,
            year=cy,
            start_date=date(cy, qs, 1).isoformat(),
            end_date=end.isoformat(),
            description=f"this quarter (Q{current_q} {cy})",
        )

    if re.search(r"\blast\s+quarter\b", q):
        current_q = (today.month - 1) // 3 + 1
        prev_q = 4 if current_q == 1 else current_q - 1
        prev_yr = cy - 1 if current_q == 1 else cy
        qs = QUARTER_MONTH_START[prev_q]
        qe = QUARTER_MONTH_END[prev_q]
        if qe == 12:
            end = date(prev_yr, 12, 31)
        else:
            end = date(prev_yr, qe + 1, 1) - timedelta(days=1)
        return TimeFilter(
            filter_type="quarter",
            quarter=prev_q,
            year=prev_yr,
            start_date=date(prev_yr, qs, 1).isoformat(),
            end_date=end.isoformat(),
            description=f"last quarter (Q{prev_q} {prev_yr})",
        )

    if re.search(r"\bthis\s+year\b", q):
        return TimeFilter(
            filter_type="year",
            year=cy,
            start_date=f"{cy}-01-01",
            end_date=f"{cy}-12-31",
            description=f"this year ({cy})",
        )

    if re.search(r"\blast\s+year\b", q):
        prev_yr = cy - 1
        return TimeFilter(
            filter_type="year",
            year=prev_yr,
            start_date=f"{prev_yr}-01-01",
            end_date=f"{prev_yr}-12-31",
            description=f"last year ({prev_yr})",
        )

    # "last N days/weeks/months"
    m_last_n = re.search(r"\blast\s+(\d+)\s+(days?|weeks?|months?)\b", q)
    if m_last_n:
        n = int(m_last_n.group(1))
        unit = m_last_n.group(2).rstrip("s")
        if unit == "day":
            start = today - timedelta(days=n)
        elif unit == "week":
            start = today - timedelta(weeks=n)
        else:  # month
            # Approximate: n * 30 days
            start = today - timedelta(days=n * 30)
        return TimeFilter(
            filter_type="range",
            start_date=start.isoformat(),
            end_date=today.isoformat(),
            description=f"last {n} {m_last_n.group(2)}",
        )

    # --- Financial year ---
    fy = _extract_financial_year(q)
    if fy:
        label = f"financial year {fy[0][:4]}-{fy[1][2:4]}"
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


def _extract_status(q: str, expansions: list[dict] | None = None) -> Optional[str]:
    """
    Extract status/stage value if present in the question.

    v2: Checks semantic expansions FIRST so that colloquial terms like
    'unpaid', 'won deals', 'open tasks' are resolved before falling through
    to the old literal keyword checks.
    """
    # --- SEMANTIC EXPANSION RESOLUTION (new in v2) ---
    if expansions:
        resolved = resolve_status_from_expansions(expansions)
        if resolved:
            return resolved

    # --- Original literal keyword checks (unchanged) ---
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
    semantic expansions, and an enriched_question suitable for injecting into
    LLM prompts.

    v2 changes:
    - Runs semantic expansion BEFORE status extraction so colloquial terms
      resolve to real enum values.
    - Attaches expansion SQL hints to ParsedIntent for use by deterministic
      SQL builders and LLM prompt injection.
    """
    q = _normalize(question)
    pi = ParsedIntent(raw_question=question)

    pi.intent_class = _extract_intent_class(q)
    pi.time_filter = _extract_time_filter(q)
    pi.metric = _extract_metric(q)
    pi.top_n = _extract_top_n(q)

    # ── SEMANTIC EXPANSION (v2 core) ──────────────────────────────────
    pi.semantic_expansions = detect_semantic_expansions(question, pi.intent_class)
    pi.expansion_sql_hints = [exp["sql_hint"] for exp in pi.semantic_expansions]

    # Status extraction now uses expansions as a priority resolver
    pi.status_filter = _extract_status(q, pi.semantic_expansions)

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

    # Inject expansion notes for the LLM — this is the key hallucination-prevention step
    expansion_block = build_expansion_note(pi.semantic_expansions)

    if enrichments:
        pi.enriched_question = question + "\n\nExtracted context:\n" + "\n".join(enrichments)
    else:
        pi.enriched_question = question

    if expansion_block:
        pi.enriched_question += expansion_block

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


# ---------------------------------------------------------------------------
# Convenience: build a WHERE-clause snippet from all expansion hints
# (for use in deterministic SQL builders that bypass the LLM entirely)
# ---------------------------------------------------------------------------

def sql_expansion_filters(pi: ParsedIntent, indent: str = "  ") -> str:
    """
    Return a multi-line SQL WHERE fragment for all detected expansions.

    Each hint is emitted as a separate AND clause.  The result is ready to
    be appended directly to a WHERE clause that already contains the
    soft-delete filter.

    Example:
        AND document->>'payment_status' IN ('draft','confirmed','partial_payment')
    """
    if not pi.expansion_sql_hints:
        return ""
    lines = []
    for hint in pi.expansion_sql_hints:
        lines.append(f"{indent}AND {hint}")
    return "\n".join(lines)