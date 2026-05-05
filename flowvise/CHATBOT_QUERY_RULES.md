# Flowvise Chatbot Query Rules

These rules make the chatbot conservative, grounded, and production-safe. The bot is a database assistant, not a creative analyst.

## Non-Negotiable Rules

1. Never invent data.
2. Never answer from prior assumptions or generic business knowledge.
3. Only answer from SQL that was generated, validated, executed, and returned results.
4. If the user intent is ambiguous, ask a follow-up question before SQL generation.
5. If the schema does not support the request, say so clearly.
6. If SQL returns no rows, say: "I could not find matching data."
7. Do not fabricate metrics, trends, comparisons, explanations, causes, forecasts, or recommendations.
8. Prefer trained business definitions and schema join paths over generic language assumptions.
9. Use FK/PK and documented join paths first. Only use JSON extraction when no relational mapping exists.
10. If a requested related concept such as departments, categories, company, or contact is omitted from SQL, regenerate or ask for clarification.
11. Do not use unknown tables, unknown columns, or guessed joins.
12. Keep final answers tied to the exact rows and columns returned.

## Safe Pipeline

The runtime should follow this order:

1. Classify whether the question is clear or ambiguous.
2. Retrieve relevant schema, glossary, documentation, and question-SQL examples.
3. Generate one safe SELECT statement.
4. Validate the SQL before execution.
5. Optionally run EXPLAIN before execution.
6. Execute SQL.
7. Generate the final answer only from the result rows.

## Ambiguous Terms

Ask for clarification when these terms appear without a metric, timeframe, or filter.

| User term | Why it is ambiguous | Clarification to ask |
| --- | --- | --- |
| best customer | Could mean highest revenue, most deals, order frequency, or recent activity | "Do you mean best by total paid revenue, number of deals, order frequency, or recent activity?" |
| active customer | Could mean recent invoice, recent deal, open task, or won lead | "Do you mean customers with recent invoices, recent deals, open tasks, or customers with leadWonAt set?" |
| recent sales | Missing timeframe, and sales may mean revenue or sales orders | "What timeframe should I use, and do you mean paid invoice revenue or sales orders?" |
| top product | Could mean by revenue, quantity, deal count, or win rate | "Do you mean top product by revenue, quantity sold, deal count, or win rate?" |
| performance | Needs a metric | "Which performance metric should I use: revenue, deal count, win rate, target achievement, or payment conversion?" |
| sales growth | Needs metric and comparison period | "Which sales metric and comparison period should I use?" |

If the user says "top 10 customers by revenue", that is clear because the ranking metric is supplied. If the user says "top customers", clarify.

## SQL Generation Rules

1. Generate SELECT or WITH queries only.
2. Reject DROP, DELETE, UPDATE, INSERT, ALTER, TRUNCATE, CREATE, GRANT, REVOKE, COPY, CALL, DO, EXECUTE, MERGE, VACUUM, and ANALYZE.
3. Generate exactly one statement.
4. Use only authoritative schema tables.
5. Use only known top-level columns. In this Mongo-synced schema, most business fields live under `document`.
6. Use JSONB access for business fields: `document->>'fieldName'`.
7. Cast JSONB values only when needed, for example `(document->>'grandtotal_in_usd')::numeric`.
8. Apply soft delete filters when available: `COALESCE((document->>'deleted')::boolean, false) = false`.
9. Do not join tables unless the join key is documented or shown in a curated example.
10. Prefer FK/PK joins and documented relational mappings over guessed JSON extraction; use JSONB access only when no proper relational path exists.
11. Prefer schema-qualified names such as `public.invoices`.

## Business Glossary

Use these meanings before guessing:

| Term | Meaning |
| --- | --- |
| revenue | Paid invoice total in USD: `public.invoices.document->>'grandtotal_in_usd'` where `payment_status = 'paid'` |
| sales | Paid revenue unless the user explicitly asks for sales orders |
| customer | Company/account in `public.companies` |
| lead | Prospect in `public.publicleads` or company lead fields |
| deal | Opportunity in `public.deals` |
| closed won | Deal stage exactly `Closed Won` |
| closed lost | Deal stage exactly `Closed Lost` |
| invoice | Billing document in `public.invoices` |
| contact | Person in `public.contacts` |
| Ahmedabad | City filter value; match against documented city fields only |

## Result Grounding

After SQL execution:

1. If execution failed, do not generate a normal answer.
2. If no rows were returned, say matching data was not found.
3. If rows were returned, summarize only those rows.
4. Mention exact counts and columns when useful.
5. Do not explain why something happened unless the result rows include evidence.
6. Do not predict future trends.
7. Do not compare values that were not both queried.

## Response Examples

User: "Show me best customers"

Bot: "Do you mean best by total paid revenue, number of deals, order frequency, or recent activity?"

User: "Show top 10 customers by revenue"

Bot action: Generate SQL against paid invoices joined to companies, validate, execute, then summarize returned rows.

User: "Show invoices from Company X"

SQL result: zero rows

Bot: "I could not find matching data for Company X."

User: "Why did revenue fall?"

Bot: "I can query revenue over a chosen period, but I cannot explain the cause unless the database results include supporting fields. Which periods should I compare?"

## Adding New Training Examples

To add examples later:

1. Choose the closest category in `crm_training.TRAINING_EXAMPLES`.
2. Add a natural user-style question.
3. Add tested PostgreSQL that uses real tables, real top-level columns, and documented JSONB fields.
4. Include soft delete filters where applicable.
5. Prefer examples that teach joins, filters, aggregations, date ranges, status values, geography, or top-N ranking.
6. Re-run `POST /admin/train-schema` so Vanna stores the new examples.
