"""
Business glossary and semantic definitions for Flowvise.

The runtime checks this module before asking Vanna/Ollama to write SQL. That
keeps business language mapped to real schema meaning, and it makes ambiguous
questions ask for clarification instead of guessing.
"""
from __future__ import annotations

import re
from typing import Any


BUSINESS_GLOSSARY: dict[str, dict[str, Any]] = {
    "revenue": {
        "definition": "Total paid customer revenue in USD.",
        "source": "public.invoices document->>'grandtotal_in_usd'",
        "filters": ["document->>'payment_status' = 'paid'", "deleted must be false"],
        "synonyms": ["sales", "income", "collection"],
    },
    "sales": {
        "definition": "Usually paid revenue unless the user explicitly asks for sales orders.",
        "source": "paid revenue uses public.invoices; sales orders use public.sales",
        "note": "Totals called sales should use paid invoices. Sales order detail/list questions should use public.sales.",
    },
    "customer": {
        "definition": "A company/account record with a business relationship.",
        "source": "public.companies",
        "filters": ["deleted must be false"],
        "note": "Different from contact, which is a person at a company.",
    },
    "lead": {
        "definition": "A prospect before conversion.",
        "source": "public.publicleads or lead fields in public.companies",
        "filters": ["deleted must be false"],
    },
    "deal": {
        "definition": "A sales opportunity tracked through pipeline stages.",
        "source": "public.deals",
        "status_values": ["Quotation Sent", "Negotiation", "Analysis - To be Quoted", "Closed Won", "Closed Lost"],
        "filters": ["deleted must be false"],
    },
    "closed won deal": {
        "definition": "A deal whose stage is Closed Won or whose dealWonAt value is set.",
        "source": "public.deals document->>'stage' = 'Closed Won'",
    },
    "closed lost deal": {
        "definition": "A deal whose stage is Closed Lost or whose dealLostAt value is set.",
        "source": "public.deals document->>'stage' = 'Closed Lost'",
    },
    "open deal": {
        "definition": "A deal that is not won and not lost.",
        "source": "public.deals",
        "filters": ["dealWonAt empty", "dealLostAt empty", "stage not in Closed Won/Closed Lost"],
    },
    "invoice": {
        "definition": "A billing document issued to a customer.",
        "source": "public.invoices",
        "payment_statuses": ["draft", "paid", "confirmed", "cancelled", "partial_payment"],
        "filters": ["deleted must be false"],
    },
    "paid invoice": {
        "definition": "Invoice where payment_status is paid.",
        "source": "public.invoices document->>'payment_status' = 'paid'",
    },
    "pending invoice": {
        "definition": "Invoice not fully paid, usually draft, confirmed, or partial_payment.",
        "source": "public.invoices",
    },
    "contact": {
        "definition": "A person at a company.",
        "source": "public.contacts",
        "fields": ["firstName", "lastName", "email", "phoneNumber", "jobTitle"],
    },
    "sales order": {
        "definition": "A sales transaction/order, often identified by an SO number.",
        "source": "public.sales",
    },
    "closed": {
        "definition": "Ambiguous unless the user says Closed Won or Closed Lost.",
        "source": "public.deals document->>'stage'",
        "note": "Never treat closed as won unless the user explicitly says won.",
    },
    "ahmedabad": {
        "definition": "City filter value.",
        "source": "document city-like fields, for example document->>'city'",
        "note": "Use case-insensitive matching when the city field is documented.",
    },
    "best customer": {
        "definition": "Ambiguous: could mean highest revenue, most deals, order frequency, or recent activity.",
        "requires_clarification": True,
        "clarification_question": "Do you mean best by total paid revenue, number of deals, order frequency, or recent activity?",
    },
    "active customer": {
        "definition": "Ambiguous: could mean recent invoices, recent deals, won lead, or activity in a timeframe.",
        "requires_clarification": True,
        "clarification_question": "Do you mean customers with recent invoices, recent deals, open tasks, or customers with leadWonAt set?",
    },
    "inactive": {
        "definition": "Ambiguous: could mean no invoices, no deals, no tasks, or no activity after a date.",
        "requires_clarification": True,
        "clarification_question": "Inactive by what signal and timeframe: no invoices, no deals, no tasks, or no activity after a specific date?",
    },
    "recent": {
        "definition": "Ambiguous unless a timeframe is supplied.",
        "requires_clarification": True,
        "clarification_question": "What timeframe should I use: last 7 days, last 30 days, this month, or a custom date range?",
    },
    "top product": {
        "definition": "Ambiguous unless ranked by revenue, quantity, deal count, or another metric.",
        "requires_clarification": True,
        "clarification_question": "Do you mean top product by revenue, quantity sold, deal count, or win rate?",
    },
    "performance": {
        "definition": "Ambiguous unless a metric is supplied.",
        "requires_clarification": True,
        "clarification_question": "Which performance metric should I use: revenue, deal count, win rate, target achievement, or payment conversion?",
    },
    "growth": {
        "definition": "Ambiguous unless metric and comparison period are supplied.",
        "requires_clarification": True,
        "clarification_question": "Which metric and comparison period should I use for growth?",
    },
}


AMBIGUOUS_PATTERNS: dict[str, dict[str, Any]] = {
    "best customer": {
        "patterns": [r"\bbest\s+customers?\b"],
        "clarification": BUSINESS_GLOSSARY["best customer"]["clarification_question"],
    },
    "active customer": {
        "patterns": [r"\bactive\s+customers?\b"],
        "clarification": BUSINESS_GLOSSARY["active customer"]["clarification_question"],
    },
    "recent": {
        "patterns": [r"\brecent\b", r"\blatest\b"],
        "clarification": BUSINESS_GLOSSARY["recent"]["clarification_question"],
        "clear_if_any": [
            r"\blast\s+\d+\s+(days?|weeks?|months?)\b",
            r"\bthis\s+(week|month|quarter|year)\b",
            r"\btoday\b",
            r"\byesterday\b",
        ],
    },
    "top": {
        "patterns": [r"\btop\b", r"\bleading\b"],
        "clarification": "Do you mean top by revenue, count, win rate, quantity, or recent activity?",
        "clear_if_any": [r"\bby\s+(revenue|amount|value|count|deal count|win rate|quantity)\b"],
    },
    "top product": {
        "patterns": [r"\btop\s+products?\b", r"\bbest\s+products?\b"],
        "clarification": BUSINESS_GLOSSARY["top product"]["clarification_question"],
        "clear_if_any": [r"\bby\s+(revenue|amount|value|count|quantity|win rate)\b"],
    },
    "performance": {
        "patterns": [r"\bperformance\b", r"\bperforming\b", r"\bhigh\s+performing\b"],
        "clarification": BUSINESS_GLOSSARY["performance"]["clarification_question"],
        "clear_if_any": [r"\b(revenue|deal count|win rate|target|achievement|conversion)\b"],
    },
    "growth": {
        "patterns": [r"\bgrowth\b", r"\btrend\b", r"\btrending\b"],
        "clarification": BUSINESS_GLOSSARY["growth"]["clarification_question"],
        "clear_if_any": [r"\b(month over month|quarter over quarter|year over year|mom|qoq|yoy)\b"],
    },
    "inactive": {
        "patterns": [r"\binactive\b"],
        "clarification": BUSINESS_GLOSSARY["inactive"]["clarification_question"],
    },
}


def detect_ambiguous_terms(question: str) -> list[str]:
    """Return unresolved ambiguous business terms in a user question."""
    q_lower = " ".join((question or "").lower().split())
    found: list[str] = []
    for term, rule in AMBIGUOUS_PATTERNS.items():
        if any(re.search(pattern, q_lower) for pattern in rule.get("patterns", [])):
            if any(re.search(pattern, q_lower) for pattern in rule.get("clear_if_any", [])):
                continue
            found.append(term)
    return found


def is_question_ambiguous(question: str) -> bool:
    """Return True when clarification should happen before SQL generation."""
    return bool(detect_ambiguous_terms(question))


def get_clarification_prompt(question: str) -> str | None:
    """Build a short clarification prompt for the first unresolved ambiguity."""
    terms = detect_ambiguous_terms(question)
    if not terms:
        return None
    rule = AMBIGUOUS_PATTERNS.get(terms[0], {})
    return rule.get("clarification") or "Please specify the metric, timeframe, and filter you want."


ENUM_MAPPINGS: dict[str, dict[str, str | list[str]]] = {
    "deal_status": {
        "closed won": "Closed Won",
        "won": "Closed Won",
        "closed lost": "Closed Lost",
        "lost": "Closed Lost",
        "quotation sent": "Quotation Sent",
        "negotiation": "Negotiation",
        "proposal": ["Quotation Sent", "Negotiation", "Analysis - To be Quoted"],
        "analysis": "Analysis - To be Quoted",
    },
    "invoice_status": {
        "paid": "paid",
        "draft": "draft",
        "confirmed": "confirmed",
        "cancelled": "cancelled",
        "partial": "partial_payment",
        "pending": ["draft", "confirmed", "partial_payment"],
        "outstanding": ["draft", "confirmed", "partial_payment"],
    },
    "lead_status": {
        "interested": ["Interested", "Intrested"],
        "nurturing": "Nurturing",
        "lost": "Lost",
        "converted": "Converted to Deal",
    },
}


SAFE_TABLES: dict[str, dict[str, Any]] = {
    "companies": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["companyName", "email", "phoneNumber", "type", "industry", "leadStatus", "leadWonAt", "leadLostAt", "city", "country", "source", "createdAt", "lastActivity", "lastBusinessDate"],
        "soft_delete": True,
    },
    "contacts": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["firstName", "lastName", "email", "phoneNumber", "jobTitle", "createdAt", "city", "country", "source"],
        "soft_delete": True,
    },
    "deals": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["name", "stage", "grand_total_in_usd", "grand_total", "subtotal", "dealWonAt", "dealLostAt", "closeDate", "company", "owner"],
        "soft_delete": True,
    },
    "invoices": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["invoice_number", "payment_status", "grandtotal_in_usd", "invoice_date", "due_date", "remaining_amount", "currency", "payment_mode", "company", "sales_order"],
        "soft_delete": True,
    },
    "sales": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["sales_number", "status", "grand_total", "grand_total_in_usd", "sales_date", "company"],
        "soft_delete": True,
    },
    "createtasks": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["Task", "status", "priority", "due_date", "owner", "company", "deal"],
        "soft_delete": True,
    },
    "publicleads": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["name", "email", "source", "leadStatus", "createdAt", "lastContactedAt", "city", "region"],
        "soft_delete": True,
    },
    "targets": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["user", "month", "year", "target", "achieved", "score"],
        "soft_delete": True,
    },
    "outreaches": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["name", "email", "city", "country", "region", "leadStatus", "totalTouches", "dataset"],
        "soft_delete": True,
    },
    "products": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["name", "technology", "status"],
        "soft_delete": True,
    },
    "meetings": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["title", "start", "end", "owner", "company", "contact"],
        "soft_delete": False,
    },
    "departments": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["name"],
        "soft_delete": True,
    },
    "technologies": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["name"],
        "soft_delete": True,
    },
    "sources": {
        "id_field": "id",
        "columns": ["id", "document", "updated_at"],
        "document_fields": ["sourceName", "name"],
        "soft_delete": True,
    },
}


def get_business_definition(term: str) -> dict[str, Any] | None:
    """Get the business definition for a term."""
    return BUSINESS_GLOSSARY.get((term or "").lower())


def normalize_enum_value(field: str, value: str) -> str | list[str] | None:
    """Normalize a user enum term to database enum value(s)."""
    enum_group = ENUM_MAPPINGS.get(field)
    if not enum_group:
        return None
    return enum_group.get((value or "").lower())


def is_safe_table(table_name: str) -> bool:
    """Check if a table appears in the curated safe schema map."""
    return table_name.split(".")[-1].strip('"') in SAFE_TABLES


def get_safe_fields(table_name: str) -> list[str] | None:
    """Get known safe JSON document fields for a table."""
    table_info = SAFE_TABLES.get(table_name.split(".")[-1].strip('"'))
    if not table_info:
        return None
    return table_info.get("document_fields", [])


def get_safe_columns(table_name: str) -> list[str] | None:
    """Get known top-level SQL columns for a table."""
    table_info = SAFE_TABLES.get(table_name.split(".")[-1].strip('"'))
    if not table_info:
        return None
    return table_info.get("columns", ["id", "document", "updated_at"])


def has_soft_delete(table_name: str) -> bool:
    """Check if a table uses document.deleted soft delete semantics."""
    table_info = SAFE_TABLES.get(table_name.split(".")[-1].strip('"'))
    return bool(table_info.get("soft_delete", False)) if table_info else False
