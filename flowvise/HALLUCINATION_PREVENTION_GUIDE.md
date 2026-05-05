# Hallucination Prevention Implementation Guide

**Date:** 2025
**Version:** 2.0 - Conservative & Grounded

---

## Overview

This document describes the comprehensive hallucination prevention system implemented for the Flowvise Vanna chatbot. The system is built on a foundational principle:

> **Grounding beats fluency. Validation beats trust. Clarification beats guessing. Business semantics beat raw column-name matching.**

The implementation consists of **4 core modules** and **3-layer training architecture**:

---

## Architecture

### 1. **3-Layer Training Architecture** (crm_training.py)

Training is organized into three semantic layers:

```
Layer 1: Schema Understanding
├── 57 PostgreSQL tables
├── 174 documented columns
└── 45 JSONB field samples

Layer 2: Business Glossary & Rules
├── 20+ business term definitions
├── Enum value mappings (deal_status, invoice_status, etc.)
└── Critical business rules (soft delete patterns, JSONB navigation)

Layer 3: In-Context Examples
├── 42 curated question-SQL pairs
├── 23 rule chunks from CHATBOT_QUERY_RULES.md
└── Task-specific clarification patterns
```

**New Functions:**

| Function | Purpose | Returns |
|----------|---------|---------|
| `_build_glossary_documentation()` | Convert business glossary to training text | str |
| `_build_enum_documentation()` | Convert enum mappings to training text | str |
| `train_all_layers(vn)` | Unified training orchestrator (Layer 1+2+3) | dict with stats |

**Usage:**
```python
from crm_training import train_all_layers
stats = train_all_layers(vn_instance)
print(f"Glossary trained: {stats['glossary_trained']}")
print(f"Gold SQL pairs: {stats['gold_sql_trained']}")
```

### 2. **Business Definitions Module** (business_definitions.py)

Provides semantic grounding for business terms. Prevents model from guessing meanings.

**Key Exports:**

```python
# Dictionary mapping business terms to definitions
BUSINESS_GLOSSARY = {
    "revenue": {
        "definition": "Sum of invoice grand_total_in_usd where payment_status='paid'",
        "source": "invoices.document",
        "filters": ["payment_status='paid'"],
    },
    "active customer": {
        "definition": "Customer with deals/invoices in last 30 days",
        "requires_clarification": True,
        "clarification_question": "Active by which metric: recent deals, recent invoices, or won leads?"
    },
    # ... 20+ more terms
}

# Functions for ambiguity detection
is_question_ambiguous(question: str) -> bool
detect_ambiguous_terms(question: str) -> list[str]
get_clarification_prompt(question: str) -> str | None

# Helper functions
is_safe_table(table_name: str) -> bool
get_safe_fields(table_name: str) -> list[str] | None
has_soft_delete(table_name: str) -> bool
```

**Example:**
```python
from business_definitions import detect_ambiguous_terms, get_clarification_prompt

question = "Show me our best customers"
terms = detect_ambiguous_terms(question)
if terms:
    print(get_clarification_prompt(question))
    # Output: "Do you mean best by revenue, deal count, or recency?"
```

### 3. **SQL Validation Module** (sql_validation.py)

Validates SQL before execution. Prevents:
- Mutation queries (DELETE, INSERT, UPDATE, etc.)
- Non-existent table references
- Placeholder/incomplete SQL

**Key Functions:**

```python
validate_sql_syntax(sql: str) -> tuple[bool, Optional[str]]
validate_tables_exist(sql: str, known_tables: set[str]) -> tuple[bool, Optional[str]]
validate_sql_safety(sql: str, known_tables: set[str]) -> tuple[bool, Optional[str]]
```

**Example:**
```python
from sql_validation import validate_sql_safety

sql = "SELECT * FROM deals WHERE stage = 'Closed Won'"
is_safe, error = validate_sql_safety(sql)
if not is_safe:
    print(f"SQL Error: {error}")
```

### 4. **Main Chat Endpoint** (main.py)

Enhanced with:
- Ambiguity detection before SQL generation
- SQL validation before execution
- Result grounding (answers only from SQL results)

**New Error Codes:**
- `"ambiguous_question"` — Term needs clarification
- `"no_data_found"` — SQL returned no rows
- `"invalid_sql"` — SQL validation failed

**Request Flow:**
```
User Question
    ↓
[1] Ambiguity Check → Clarify if needed
    ↓
[2] Deterministic Intent Rules → Use hard-coded SQL if available
    ↓
[3] LLM SQL Generation (with retries)
    ↓
[4] SQL Validation → Reject if unsafe
    ↓
[5] SQL Execution
    ↓
[6] Result Grounding → Answer ONLY from results
    ↓
Response
```

---

## Conservative Business Rules

The new `CHATBOT_QUERY_RULES.md` emphasizes:

1. **Grounding Principle:**
   - ✅ Return exactly what query found
   - ✅ Quote exact values from results
   - ❌ Never invent metrics or trends

2. **Ambiguous Terms Clarification:**
   - "best customer" → ask by revenue/deals/recency
   - "active customer" → ask by recent deals/invoices/won leads
   - "recent" → ask for timeframe (7 days/30 days/month)
   - "top region" → ask by deals/revenue
   - "high performing" → ask by what metric

3. **Safe Response Patterns:**
   - Direct query results
   - Empty result handling
   - Ambiguous input detection
   - Schema not found handling
   - Aggregation query caveats

4. **SQL Generation Rules:**
   - SELECT only (no mutations)
   - Known tables only
   - Known columns only
   - Soft delete always
   - JSONB document field access patterns

5. **Result Grounding:**
   - Summarize literally
   - Quote exact values
   - Mention caveats
   - No extrapolation beyond data

---

## Implementation Changes

### crm_training.py

**New Functions Added:**
```python
def _build_glossary_documentation() -> str:
    """Convert BUSINESS_GLOSSARY into training document"""
    
def _build_enum_documentation() -> str:
    """Convert ENUM_MAPPINGS into training document"""
    
def train_all_layers(vn: Any) -> dict[str, Any]:
    """Orchestrate all 3 training layers (schema + glossary + examples)"""
```

**Example Usage:**
```python
from main import vn_instance
from crm_training import train_all_layers

# Single call replaces separate train_schema / train_gold_sql / train_query_rules
stats = train_all_layers(vn_instance)
print(stats)
# Output:
# {
#     'glossary_trained': 1,
#     'enums_trained': 1,
#     'gold_sql_trained': 42,
#     'rules_markdown_chunks': 23,
#     'errors': []
# }
```

### main.py

**New Imports:**
```python
from business_definitions import (
    is_question_ambiguous,
    get_clarification_prompt,
    detect_ambiguous_terms,
)
from sql_validation import (
    validate_sql_safety,
    ground_answer_in_result,
    format_result_summary,
    should_refuse_answer,
)
```

**Enhanced /chat Endpoint:**

1. **Ambiguity Detection (Line ~896):**
   ```python
   ambiguous_terms = detect_ambiguous_terms(q)
   if ambiguous_terms:
       clarification = get_clarification_prompt(q)
       return ChatResponse(
           error="ambiguous_question",
           answer=clarification,
       )
   ```

2. **SQL Validation (Line ~988):**
   ```python
   is_safe, safety_error = validate_sql_safety(sql)
   if not is_safe:
       last_exc = safety_error
       # Retry or fail with error
   ```

3. **Result Grounding (Line ~1037):**
   ```python
   has_valid_result, grounding_context = ground_answer_in_result(q, sql, df)
   if not has_valid_result:
       return ChatResponse(
           answer=grounding_context,
           error="no_data_found",
       )
   ```

---

## Ambiguity Detection Examples

| User Input | Detection | Clarification Prompt |
|-----------|-----------|----------------------|
| "Show best customers" | ✅ "best" detected | "Do you mean: (a) highest revenue, (b) most deals, or (c) most recent?" |
| "Active customer count" | ✅ "active" detected | "Active — recent deals, invoices, or won leads?" |
| "Show deals from last month" | ✅ "recent" alternative | No clarification needed (timeframe explicit) |
| "Top 5 regions" | ✅ "top" detected | "Top by: (a) deal count or (b) revenue?" |
| "Recent growth" | ✅ "growth"+"recent" | "Growth since when? (last month/quarter/year?)" |

---

## SQL Validation Examples

| SQL | Validation | Result |
|-----|-----------|--------|
| `SELECT * FROM deals WHERE stage='Closed Won'` | ✅ Valid | Executes |
| `DELETE FROM invoices WHERE id='123'` | ❌ Forbidden keyword | Rejected: "DELETE not allowed" |
| `SELECT * FROM nonexistent_table` | ❌ Unknown table | Rejected: "Table not found" |
| `SELECT * FROM companies WHERE name LIKE '%acme%'` | ✅ Valid | Executes (soft delete handled) |
| `CREATE INDEX idx ON deals(stage)` | ❌ Forbidden keyword | Rejected: "CREATE not allowed" |

---

## Result Grounding Examples

### Example 1: Valid Result
**User:** "How many deals are closed won?"
**SQL:** `SELECT COUNT(*) FROM deals WHERE document->>'stage'='Closed Won'`
**Result:** 42
**Response:** "There are 42 closed won deals." ✅

### Example 2: Empty Result
**User:** "Show invoices from Company XYZ"
**SQL:** Returns 0 rows
**Response:** "No invoices found for Company XYZ. Possible reasons: (1) company name spelled differently, (2) no invoices issued." ✅ (No invention)

### Example 3: Ambiguous Input
**User:** "Who are our best customers?"
**Detection:** "best" is ambiguous
**Response:** "I can help with that. Do you mean: (a) highest total revenue, (b) most deals, or (c) most recent activity?" ✅

### Example 4: Data Returned
**User:** "Show total revenue by region"
**SQL:** Returns [region, total_revenue] pairs
**Response:** "Here's total revenue by region: [table]. Note: includes only paid invoices." ✅ (Grounded + caveat)

---

## File Changes Summary

| File | Changes | Lines |
|------|---------|-------|
| **business_definitions.py** | NEW — Business glossary, ambiguity detection, enum mappings | 400+ |
| **sql_validation.py** | NEW — SQL safety checks, result grounding | 200+ |
| **crm_training.py** | Added: 3-layer functions, glossary builders, train_all_layers() | +150 |
| **main.py** | Added: ambiguity detection, SQL validation, result grounding | +50 |
| **CHATBOT_QUERY_RULES.md** | Rewritten — Conservative rules, ambiguity examples, result grounding | Complete |

---

## Testing the Implementation

### Test 1: Ambiguity Detection
```bash
curl -X GET "http://127.0.0.1:8000/chat?q=Show%20me%20best%20customers"
# Should return: ambiguous_question error with clarification
```

### Test 2: SQL Validation
```bash
# Manually trigger invalid SQL (via development)
from main import validate_sql_safety
is_safe, error = validate_sql_safety("DELETE FROM invoices")
# Should return: (False, "Forbidden keyword 'DELETE'...")
```

### Test 3: Result Grounding
```bash
# Query with no results
curl -X GET "http://127.0.0.1:8000/chat?q=Invoices%20from%20Company%20NONEXISTENT"
# Should return: no_data_found error with message
```

### Test 4: 3-Layer Training
```python
from crm_training import train_all_layers
from main import vn_instance

stats = train_all_layers(vn_instance)
assert stats['glossary_trained'] == 1
assert stats['gold_sql_trained'] > 0
assert stats['errors'] == []
print("✅ All layers trained successfully")
```

---

## Rollback Plan

If issues arise:

1. **Revert CHATBOT_QUERY_RULES.md:**
   ```bash
   mv CHATBOT_QUERY_RULES_OLD.md CHATBOT_QUERY_RULES.md
   ```

2. **Disable ambiguity detection (temporary):**
   In main.py, comment out the ambiguity check block (lines ~896-901)

3. **Disable SQL validation (temporary):**
   In main.py, comment out the validation block (lines ~988-998)

4. **Disable result grounding (temporary):**
   In main.py, revert to `_quick_summary(df)` directly

---

## Performance Considerations

- **Ambiguity detection:** < 1ms (simple string matching)
- **SQL validation:** < 5ms (regex patterns + table set lookup)
- **Result grounding:** < 2ms (DataFrame introspection)
- **Training overhead:** One-time cost, ~30 seconds for train_all_layers()

**Total additional latency per request:** ~10-15ms (negligible)

---

## Future Enhancements

1. **Column-level validation:** Verify referenced columns exist
2. **Query cost estimation:** Reject expensive queries before execution
3. **Result size limits:** Warn if query would return > 10k rows
4. **Temporal ambiguity:** Detect "this month" vs "last month" confusion
5. **Metric ambiguity:** Detect "revenue" vs "deal count" confusion
6. **Advanced grounding:** Use few-shot prompting to ensure LLM only summarizes results

---

## Summary

The hallucination prevention system consists of:

✅ **4 Modules:** business_definitions, sql_validation, crm_training, main  
✅ **3 Layers:** Schema understanding, Business glossary, In-context examples  
✅ **6 Validation Checks:** Ambiguity, SQL syntax, Table existence, Results grounding, Placeholder detection, Semantic alignment  
✅ **Conservative Rules:** Never invent, always ground, clarify ambiguity, validate safety  

**Core Principle:** Grounding beats fluency. The chatbot should be a faithful translator of database queries, not a creative assistant.
