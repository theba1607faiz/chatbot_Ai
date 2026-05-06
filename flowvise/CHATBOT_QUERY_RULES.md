# FLOWVISE CHATBOT QUERY RULES
## Complete PostgreSQL Translation Guide — All Modules

---

## GLOBAL SCHEMA FACTS (Read Before Any Query)

All tables live in the `public` schema. Every table has three top-level SQL columns:
- `id` — primary key (UUID or ObjectId string)
- `document` — JSONB blob containing all business fields
- `updated_at` — timestamp of last update

**Soft delete pattern** (apply to all tables marked soft-delete):
```sql
COALESCE((document->>'deleted')::boolean, false) = false
```

**Outreaches soft delete** uses a different field:
```sql
COALESCE((document->>'isDeleted')::boolean, false) = false
```

---

## SCHEMA QUICK REFERENCE

| Table | Key document fields | Soft Delete |
|---|---|---|
| `public.companies` | companyName, email, phoneNumber, type, industry, leadStatus, leadWonAt, leadLostAt, city, country, source, companyOwner, region, createdAt, lastActivity, lastBusinessDate, annualRevenue, websiteUrl, Currency, BillingAddress | `deleted=false` |
| `public.contacts` | firstName, lastName, email, phoneNumber, jobTitle, contactOwner, company (UUID→companies), source, createdAt, lastActivity, lifecycleStage, leadStatus, birthday | `deleted=false` |
| `public.deals` | name, stage, grand_total, grand_total_in_usd, subtotal, dealWonAt, dealLostAt, closeDate, company (UUID→companies), owner (UUID→users), contact (UUID→contacts), sequence_number, type, lineItems | `deleted=false` |
| `public.invoices` | invoice_number, payment_status, grandtotal_in_usd, grand_total, subtotal, subtotal_in_usd, tax_amount, discount_amount, currency, invoice_date, due_date, payment_date, remaining_amount, payment_mode, company (UUID→companies), invoiceOwner (UUID→users), so_number (UUID→sales), items, payment_history | `deleted=false` |
| `public.sales` | sales_number, status, grand_total, grand_total_in_usd, subtotal, tax_amount, tax_name, discount_amount, sales_date, sales_updated_date, company (UUID→companies), salesOwner (UUID→users), items | `deleted=false` |
| `public.createtasks` | Task, status, priority, category, due_date, closedDate, createdAt, note, createdBy (UUID→users), company (UUID→companies), companyId (UUID→companies), dealsId (UUID→deals), contectId (UUID→contacts), invoiceId (UUID→invoices), salesId (UUID→sales), setToRepeat, reminder, description | `deleted=false` |
| `public.meetings` | title, start, end, location, description, attendees (JSON array of email strings), createdBy (UUID→users), company (UUID→companies), contact (UUID→contacts) | none |
| `public.targets` | user (UUID→users), month (0-indexed: Jan=0…Dec=11), year, targetInUSD, teamName | none |
| `public.outreaches` | name, email, designation, city, country, status, leadStatus, priority, sourceFile (=dataset/CSV name), region (UUID→regions), assignedTo (UUID→users), ReminderDate, interestedDate, totalTouches | `isDeleted=false` |
| `public.publicleads` | name, email, source, leadStatus, createdAt, lastContactedAt, city, region | `deleted=false` |
| `public.products` | name, technology (UUID→technologies), status, unit_cost, currency, product_type (UUID→projecttypes), isActive | none |
| `public.technologies` | name | `deleted=false` |
| `public.departments` | name | `deleted=false` |
| `public.sources` | sourceName, name | `deleted=false` |
| `public.regions` | name | `deleted=false` |
| `public.users` | firstName, lastName, email, role, teamName | none |

---

## CRITICAL RULES — ALWAYS APPLY

```
RULE 01 — Revenue: ALWAYS use public.invoices. NEVER use public.sales for revenue amounts.
RULE 02 — Paid revenue: filter document->>'payment_status' = 'paid', use grandtotal_in_usd for USD.
RULE 03 — Soft delete: COALESCE((document->>'deleted')::boolean, false) = false for all except outreaches.
RULE 04 — Open deals: dealWonAt IS NULL (empty string or null) AND dealLostAt IS NULL.
RULE 05 — Won deals: document->>'dealWonAt' IS NOT NULL AND document->>'dealWonAt' != ''.
RULE 06 — Lost deals: document->>'dealLostAt' IS NOT NULL AND document->>'dealLostAt' != ''.
RULE 07 — Deal number format: ELS + sequence_number zero-padded to 3 digits. ELS007 = sequence_number 7.
RULE 08 — targets.month is 0-indexed: January=0, February=1 … December=11.
RULE 09 — Achieved (targets): SUM(grandtotal_in_usd) FROM invoices WHERE invoiceOwner=userId AND payment_status='paid' for that month/year.
RULE 10 — Remaining invoice amount: grandtotal_in_usd MINUS sum of payment_history elements' payment_amount_in_usd.
RULE 11 — "Customer since" date = document->>'leadWonAt' in companies.
RULE 12 — Indian FY2025: April 1, 2024 to March 31, 2025. Default to Indian financial year.
RULE 13 — "Intrested" is stored with that exact spelling, NOT "Interested".
RULE 14 — payment_status enum: 'draft' | 'paid' | 'confirmed' | 'cancelled' | 'partial_payment'.
RULE 15 — Outreach status enum: 'Unassigned' | 'Not Contacted' | 'Contacted' | 'Followup' | 'Converted to Deal'.
RULE 16 — Outreach leadStatus enum: '-' | 'Nurturing' | 'Lost' | 'Intrested' | 'Mislabeled' | 'Converted to Deal' | 'To Be Verified' | 'Verified'.
RULE 17 — company.type enum: 'Prospect' | 'Partner' | 'Reseller' | 'Vendor' | 'Other'.
RULE 18 — createtasks.status enum: 'Pending' | 'Completed'. category: 'Open' | 'Close'. priority: 'Low' | 'Medium' | 'High'.
RULE 19 — "This week" = Monday 00:00:00 to Sunday 23:59:59 of current ISO week.
RULE 20 — "Last month" = first to last day of the previous calendar month.
RULE 21 — deals and sales are NOT directly linked. They share a company field. Join via company.
RULE 22 — Each invoice links to exactly ONE sales order via document->>'so_number' (UUID ref to public.sales).
RULE 23 — Task assignee = createtasks.document->>'createdBy'. There is no separate assignee field.
RULE 24 — "Stuck deal" = open deal where updated_at < NOW() - INTERVAL '7 days' in a named pipeline stage.
RULE 25 — Outreach "dataset" = document->>'sourceFile' field (stores CSV/dataset file name).
RULE 26 — annualRevenue in companies is stored as a String. Cast to numeric for comparisons.
RULE 27 — meetings.attendees is a JSON array of email strings, NOT UUID references.
RULE 28 — Score = (achievedUSD / targetInUSD) * 100. Growth Potential = targetInUSD - achievedUSD.
RULE 29 — All name lookups are case-insensitive: use ILIKE or LOWER().
RULE 30 — Never SELECT *. Only fetch documented fields from the JSONB document.
RULE 31 — Always apply soft delete filters unless the table has none (meetings, targets).
RULE 32 — "Pending invoice" = payment_status IN ('draft','confirmed','partial_payment').
RULE 33 — "Overdue invoice" = pending invoice where due_date < NOW().
RULE 34 — Contacts join to companies via document->>'company' = companies.id.
RULE 35 — Deals join to companies via document->>'company' = companies.id.
RULE 36 — Invoices join to companies via document->>'company' = companies.id.
RULE 37 — Sales join to companies via document->>'company' = companies.id.
```

---

## ENUM REFERENCE

### Deal Stages
- `Quotation Sent`
- `Negotiation`
- `Analysis - To be Quoted`
- `Closed Won`
- `Closed Lost`

### Invoice Payment Status
- `draft` — created, not sent
- `confirmed` — sent/approved, unpaid
- `paid` — fully paid
- `cancelled` — voided
- `partial_payment` — partially paid

### Sales Order Status
- `draft`
- `confirmed`
- `cancelled`

### Task Status / Priority / Category
- status: `Pending` | `Completed`
- priority: `Low` | `Medium` | `High`
- category: `Open` | `Close`

---

## SECTION 1 — CRM GENERAL QUERIES (1–55)

---

### Q1 — Get details for company: [name]

```sql
SELECT
  document->>'companyName'       AS company_name,
  document->>'email'             AS email,
  document->>'phoneNumber'       AS phone,
  document->>'type'              AS type,
  document->>'industry'          AS industry,
  document->>'country'           AS country,
  document->>'city'              AS city,
  document->>'leadStatus'        AS lead_status,
  document->>'leadWonAt'         AS customer_since,
  document->>'lastBusinessDate'  AS last_business_date,
  document->>'lastActivity'      AS last_activity,
  document->>'annualRevenue'     AS annual_revenue,
  document->>'websiteUrl'        AS website,
  document->>'createdAt'         AS created_at,
  document->>'companyOwner'      AS owner_id,
  document->>'source'            AS source_id,
  document->>'region'            AS region_id
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'companyName') ILIKE LOWER('%[name]%')
LIMIT 1;
```
**Then lookup:** owner name from `public.users` on owner_id, source name from `public.sources`, region from `public.regions`.

---

### Q2 — Get details for contact: [name]

```sql
SELECT
  document->>'firstName'    AS first_name,
  document->>'lastName'     AS last_name,
  document->>'email'        AS email,
  document->>'phoneNumber'  AS phone,
  document->>'jobTitle'     AS job_title,
  document->>'lifecycleStage' AS lifecycle_stage,
  document->>'leadStatus'   AS lead_status,
  document->>'company'      AS company_id,
  document->>'contactOwner' AS owner_id,
  document->>'source'       AS source_id,
  document->>'birthday'     AS birthday,
  document->>'lastActivity' AS last_activity,
  document->>'createdAt'    AS created_at
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (
    LOWER(document->>'firstName') ILIKE LOWER('%[name]%')
    OR LOWER(document->>'lastName') ILIKE LOWER('%[name]%')
    OR LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[name]%')
  )
LIMIT 1;
```

---

### Q3 — Get details for deal: [name or deal number]

```sql
-- By name:
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total'       AS grand_total,
  document->>'grand_total_in_usd' AS grand_total_usd,
  document->>'closeDate'         AS close_date,
  document->>'dealWonAt'         AS won_at,
  document->>'dealLostAt'        AS lost_at,
  document->>'type'              AS deal_type,
  document->>'company'           AS company_id,
  document->>'owner'             AS owner_id,
  document->>'contact'           AS contact_id,
  document->>'sequence_number'   AS seq_num,
  document->>'lineItems'         AS line_items,
  document->>'createdAt'         AS created_at,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (
    LOWER(document->>'name') ILIKE LOWER('%[name]%')
    OR document->>'sequence_number' = '[numeric_part_of_deal_number]'
  )
LIMIT 1;
```

---

### Q4 — Get details for invoice: [invoice number]

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grand_total'       AS grand_total,
  document->>'grandtotal_in_usd' AS grand_total_usd,
  document->>'currency'          AS currency,
  document->>'subtotal'          AS subtotal,
  document->>'tax_amount'        AS tax_amount,
  document->>'discount_amount'   AS discount_amount,
  document->>'invoice_date'      AS invoice_date,
  document->>'due_date'          AS due_date,
  document->>'payment_date'      AS payment_date,
  document->>'remaining_amount'  AS remaining_amount,
  document->>'payment_mode'      AS payment_mode,
  document->>'company'           AS company_id,
  document->>'invoiceOwner'      AS owner_id,
  document->>'so_number'         AS sales_order_id,
  document->'items'              AS line_items,
  document->'payment_history'    AS payment_history
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'invoice_number' = '[invoice_number]';
```

---

### Q5 — Get details for sales order: [SO number]

```sql
SELECT
  document->>'sales_number'      AS sales_number,
  document->>'status'            AS status,
  document->>'grand_total'       AS grand_total,
  document->>'grand_total_in_usd' AS grand_total_usd,
  document->>'subtotal'          AS subtotal,
  document->>'tax_amount'        AS tax_amount,
  document->>'tax_name'          AS tax_name,
  document->>'discount_amount'   AS discount_amount,
  document->>'sales_date'        AS sales_date,
  document->>'sales_updated_date' AS updated_date,
  document->>'company'           AS company_id,
  document->>'salesOwner'        AS owner_id,
  document->'items'              AS line_items,
  document->>'createdAt'         AS created_at
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND UPPER(document->>'sales_number') = UPPER('[so_number]');
```

---

### Q6 — Get tasks linked to company: [company]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[company]%')
  LIMIT 1
)
SELECT
  t.document->>'Task'        AS task_title,
  t.document->>'status'      AS status,
  t.document->>'priority'    AS priority,
  t.document->>'due_date'    AS due_date,
  t.document->>'closedDate'  AS closed_date,
  t.document->>'category'    AS category,
  t.document->>'note'        AS note,
  t.document->>'createdBy'   AS owner_id
FROM public.createtasks t, co
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND (
    t.document->>'company' = co.id::text
    OR t.document->>'companyId' = co.id::text
  )
ORDER BY t.document->>'due_date' ASC;
```

---

### Q7 — Get tasks linked to deal: [deal name or number]

```sql
WITH d AS (
  SELECT id FROM public.deals
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND (
      LOWER(document->>'name') ILIKE LOWER('%[deal]%')
      OR document->>'sequence_number' = '[numeric_part]'
    )
  LIMIT 1
)
SELECT
  t.document->>'Task'       AS task_title,
  t.document->>'status'     AS status,
  t.document->>'priority'   AS priority,
  t.document->>'due_date'   AS due_date,
  t.document->>'category'   AS category,
  t.document->>'note'       AS note,
  t.document->>'createdBy'  AS owner_id
FROM public.createtasks t, d
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND t.document->>'dealsId' = d.id::text
ORDER BY t.document->>'due_date' ASC;
```

---

### Q8 — Get contacts linked to company: [company]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[company]%')
  LIMIT 1
)
SELECT
  c.document->>'firstName'   AS first_name,
  c.document->>'lastName'    AS last_name,
  c.document->>'email'       AS email,
  c.document->>'phoneNumber' AS phone,
  c.document->>'jobTitle'    AS job_title,
  c.document->>'leadStatus'  AS lead_status,
  c.document->>'createdAt'   AS created_at,
  c.document->>'contactOwner' AS owner_id
FROM public.contacts c, co
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'company' = co.id::text
ORDER BY c.document->>'createdAt' DESC;
```

---

### Q9 — Get deals linked to company: [company]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[company]%')
  LIMIT 1
)
SELECT
  d.document->>'name'             AS deal_name,
  d.document->>'stage'            AS stage,
  d.document->>'grand_total_in_usd' AS value_usd,
  d.document->>'closeDate'        AS close_date,
  d.document->>'dealWonAt'        AS won_at,
  d.document->>'dealLostAt'       AS lost_at,
  d.document->>'owner'            AS owner_id,
  d.document->>'createdAt'        AS created_at,
  CONCAT('ELS', LPAD(d.document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals d, co
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND d.document->>'company' = co.id::text
ORDER BY d.document->>'createdAt' DESC;
```

---

### Q10 — Get invoices linked to company: [company]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[company]%')
  LIMIT 1
)
SELECT
  i.document->>'invoice_number'    AS invoice_number,
  i.document->>'payment_status'    AS payment_status,
  i.document->>'grand_total'       AS grand_total,
  i.document->>'grandtotal_in_usd' AS grand_total_usd,
  i.document->>'currency'          AS currency,
  i.document->>'invoice_date'      AS invoice_date,
  i.document->>'due_date'          AS due_date,
  i.document->>'payment_date'      AS payment_date,
  i.document->>'invoiceOwner'      AS owner_id
FROM public.invoices i, co
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'company' = co.id::text
ORDER BY i.document->>'invoice_date' DESC;
```

---

### Q11 — Get sales orders linked to company: [company]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[company]%')
  LIMIT 1
)
SELECT
  s.document->>'sales_number'  AS sales_number,
  s.document->>'status'        AS status,
  s.document->>'grand_total'   AS grand_total,
  s.document->>'sales_date'    AS sales_date,
  s.document->>'salesOwner'    AS owner_id
FROM public.sales s, co
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
  AND s.document->>'company' = co.id::text
ORDER BY s.document->>'sales_date' DESC;
```

---

### Q12 — Get meetings for today

```sql
SELECT
  document->>'title'       AS title,
  document->>'start'       AS start_time,
  document->>'end'         AS end_time,
  document->>'location'    AS location,
  document->>'description' AS description,
  document->'attendees'    AS attendees,
  document->>'createdBy'   AS creator_id
FROM public.meetings
WHERE (document->>'start')::timestamptz >= DATE_TRUNC('day', NOW() AT TIME ZONE 'UTC')
  AND (document->>'start')::timestamptz <  DATE_TRUNC('day', NOW() AT TIME ZONE 'UTC') + INTERVAL '1 day'
ORDER BY (document->>'start')::timestamptz ASC;
```

---

### Q13 — Get upcoming meetings for user: [user]

```sql
WITH u AS (
  SELECT id, document->>'email' AS email FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  m.document->>'title'       AS title,
  m.document->>'start'       AS start_time,
  m.document->>'end'         AS end_time,
  m.document->>'location'    AS location,
  m.document->'attendees'    AS attendees
FROM public.meetings m, u
WHERE (m.document->>'start')::timestamptz > NOW()
  AND (
    m.document->>'createdBy' = u.id::text
    OR m.document->'attendees' ? u.email
  )
ORDER BY (m.document->>'start')::timestamptz ASC;
```

---

### Q14 — Get all open tasks for user: [user]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  t.document->>'Task'      AS task_title,
  t.document->>'priority'  AS priority,
  t.document->>'due_date'  AS due_date,
  t.document->>'category'  AS category,
  t.document->>'note'      AS note,
  CASE WHEN (t.document->>'due_date')::date < CURRENT_DATE THEN true ELSE false END AS is_overdue
FROM public.createtasks t, u
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND t.document->>'status' = 'Pending'
  AND t.document->>'createdBy' = u.id::text
ORDER BY (t.document->>'due_date')::date ASC;
```

---

### Q15 — Get tasks due on date: [date]

```sql
SELECT
  document->>'Task'      AS task_title,
  document->>'status'    AS status,
  document->>'priority'  AS priority,
  document->>'due_date'  AS due_date,
  document->>'category'  AS category,
  document->>'createdBy' AS owner_id
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'due_date') = '[date]'::date
ORDER BY document->>'priority' DESC;
```

---

### Q16 — Get deals in stage: [stage]

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'closeDate'         AS close_date,
  document->>'owner'             AS owner_id,
  document->>'company'           AS company_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'stage') = LOWER('[stage]')
ORDER BY (document->>'grand_total_in_usd')::numeric DESC;
```

**Stage values:** `Quotation Sent` | `Negotiation` | `Analysis - To be Quoted` | `Closed Won` | `Closed Lost`

---

### Q17 — Get deals closing on date: [date]

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'closeDate'         AS close_date,
  document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'closeDate') = '[date]'::date
ORDER BY document->>'name' ASC;
```

---

### Q18 — Get invoices due on date: [date]

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grandtotal_in_usd' AS amount_usd,
  document->>'due_date'          AS due_date,
  document->>'company'           AS company_id
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'due_date') = '[date]'::date
ORDER BY document->>'invoice_number';
```

---

### Q19 — Get invoices with status: [Paid/Unpaid/Partial]

```sql
-- Map user terms: Unpaid → ('draft','confirmed'), Partial → 'partial_payment', Paid → 'paid'
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grandtotal_in_usd' AS amount_usd,
  document->>'invoice_date'      AS invoice_date,
  document->>'due_date'          AS due_date,
  document->>'company'           AS company_id
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' IN ('[status1]', '[status2]')
ORDER BY document->>'invoice_date' DESC;
```

---

### Q20 — Get sales orders with status: [Draft/Confirm/Cancelled]

```sql
SELECT
  document->>'sales_number' AS sales_number,
  document->>'status'       AS status,
  document->>'grand_total'  AS grand_total,
  document->>'sales_date'   AS sales_date,
  document->>'company'      AS company_id
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'status') = LOWER('[status]')
ORDER BY document->>'sales_date' DESC;
```

---

### Q21 — Get companies by region: [region]

```sql
WITH r AS (
  SELECT id FROM public.regions
  WHERE LOWER(document->>'name') ILIKE LOWER('%[region]%')
  LIMIT 1
)
SELECT
  c.document->>'companyName'   AS company_name,
  c.document->>'email'         AS email,
  c.document->>'phoneNumber'   AS phone,
  c.document->>'type'          AS type,
  c.document->>'country'       AS country,
  c.document->>'leadStatus'    AS lead_status
FROM public.companies c, r
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'region' = r.id::text
ORDER BY c.document->>'companyName' ASC;
```

---

### Q22 — Get companies by source: [source]

```sql
WITH s AS (
  SELECT id FROM public.sources
  WHERE LOWER(COALESCE(document->>'sourceName', document->>'name')) ILIKE LOWER('%[source]%')
  LIMIT 1
)
SELECT
  c.document->>'companyName' AS company_name,
  c.document->>'email'       AS email,
  c.document->>'country'     AS country,
  c.document->>'createdAt'   AS created_at
FROM public.companies c, s
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'source' = s.id::text
ORDER BY c.document->>'companyName' ASC;
```

---

### Q23 — Get contacts by job title: [title]

```sql
SELECT
  document->>'firstName'    AS first_name,
  document->>'lastName'     AS last_name,
  document->>'email'        AS email,
  document->>'phoneNumber'  AS phone,
  document->>'jobTitle'     AS job_title,
  document->>'company'      AS company_id
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'jobTitle') ILIKE LOWER('%[title]%')
ORDER BY document->>'lastName' ASC;
```

---

### Q24 — Get contacts created on date: [date]

```sql
SELECT
  document->>'firstName'   AS first_name,
  document->>'lastName'    AS last_name,
  document->>'email'       AS email,
  document->>'jobTitle'    AS job_title,
  document->>'createdAt'   AS created_at
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'createdAt') = '[date]'::date
ORDER BY document->>'createdAt' ASC;
```

---

### Q25 — Get deals owned by user: [user]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  d.document->>'name'              AS deal_name,
  d.document->>'stage'             AS stage,
  d.document->>'grand_total_in_usd' AS value_usd,
  d.document->>'closeDate'         AS close_date,
  d.document->>'dealWonAt'         AS won_at,
  d.document->>'company'           AS company_id,
  CONCAT('ELS', LPAD(d.document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals d, u
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND d.document->>'owner' = u.id::text
ORDER BY d.document->>'createdAt' DESC;
```

---

### Q26 — Get companies owned by user: [user]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  c.document->>'companyName'   AS company_name,
  c.document->>'email'         AS email,
  c.document->>'type'          AS type,
  c.document->>'leadStatus'    AS lead_status,
  c.document->>'country'       AS country,
  c.document->>'createdAt'     AS created_at
FROM public.companies c, u
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyOwner' = u.id::text
ORDER BY c.document->>'companyName' ASC;
```

---

### Q27 — Get pipeline summary for period: [range]

```sql
SELECT
  document->>'stage'                          AS stage,
  COUNT(*)                                    AS deal_count,
  SUM((document->>'grand_total_in_usd')::numeric) AS total_value_usd
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'dealWonAt' IS NULL
  AND document->>'dealLostAt' IS NULL
  AND (document->>'closeDate')::date BETWEEN '[start_date]' AND '[end_date]'
GROUP BY document->>'stage'
ORDER BY total_value_usd DESC;
```

---

### Q28 — Get leads by source for period

```sql
SELECT
  document->>'source'     AS source_id,
  document->>'leadStatus' AS lead_status,
  COUNT(*)                AS lead_count
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'leadStatus' IS NOT NULL
  AND (document->>'createdAt')::date BETWEEN '[start_date]' AND '[end_date]'
GROUP BY document->>'source', document->>'leadStatus'
ORDER BY lead_count DESC;
```

---

### Q29 — Get deals by stage for period

```sql
SELECT
  document->>'stage'                          AS stage,
  COUNT(*)                                    AS deal_count,
  SUM((document->>'grand_total_in_usd')::numeric) AS total_value_usd,
  AVG((document->>'grand_total_in_usd')::numeric) AS avg_deal_size_usd
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'createdAt')::date BETWEEN '[start_date]' AND '[end_date]'
GROUP BY document->>'stage'
ORDER BY total_value_usd DESC;
```

---

### Q30 — Get revenue summary for period

```sql
SELECT
  SUM((document->>'grandtotal_in_usd')::numeric) AS total_revenue_usd,
  COUNT(*)                                        AS invoice_count,
  MIN((document->>'grandtotal_in_usd')::numeric) AS min_invoice_usd,
  MAX((document->>'grandtotal_in_usd')::numeric) AS max_invoice_usd,
  AVG((document->>'grandtotal_in_usd')::numeric) AS avg_invoice_usd
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' = 'paid'
  AND (document->>'invoice_date')::date BETWEEN '[start_date]' AND '[end_date]';
```

---

### Q31 — Get regional performance for period

```sql
SELECT
  c.document->>'region'                          AS region_id,
  COUNT(DISTINCT i.id)                           AS invoice_count,
  SUM((i.document->>'grandtotal_in_usd')::numeric) AS revenue_usd
FROM public.invoices i
JOIN public.companies c ON c.id::text = i.document->>'company'
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
  AND (i.document->>'invoice_date')::date BETWEEN '[start_date]' AND '[end_date]'
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
GROUP BY c.document->>'region'
ORDER BY revenue_usd DESC;
```
**Then lookup** region names from `public.regions`.

---

### Q32 — Get top products for period

**Clarify first:** "Do you mean top product by revenue, quantity sold, deal count, or win rate?"

Once clarified — by revenue:
```sql
SELECT
  item->>'name'                                AS product_name,
  SUM((item->>'quantity')::numeric)            AS total_qty,
  SUM((item->>'total_price')::numeric)         AS total_revenue
FROM public.invoices i,
     jsonb_array_elements(i.document->'items') AS item
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
  AND (i.document->>'invoice_date')::date BETWEEN '[start_date]' AND '[end_date]'
GROUP BY item->>'name'
ORDER BY total_revenue DESC
LIMIT 10;
```

---

### Q33 — Get lost leads and reasons for period

```sql
SELECT
  document->>'companyName'  AS company_name,
  document->>'leadStatus'   AS lead_status,
  document->>'leadLostAt'   AS lost_at,
  document->>'country'      AS country
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'leadStatus' = 'Lost'
  AND (document->>'leadLostAt')::date BETWEEN '[start_date]' AND '[end_date]'
ORDER BY document->>'leadLostAt' DESC;
```

---

### Q34 — Get target details for user: [user]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  t.document->>'month'       AS month_0indexed,
  t.document->>'year'        AS year,
  t.document->>'targetInUSD' AS target_usd,
  t.document->>'teamName'    AS team
FROM public.targets t, u
WHERE t.document->>'user' = u.id::text
ORDER BY (t.document->>'year')::int DESC, (t.document->>'month')::int DESC;
```
**Note:** month is 0-indexed. January=0, December=11. Add 1 when displaying.

---

### Q35 — Get target vs achieved for all users

```sql
WITH achieved AS (
  SELECT
    document->>'invoiceOwner' AS user_id,
    DATE_PART('year', (document->>'invoice_date')::date)  AS yr,
    DATE_PART('month', (document->>'invoice_date')::date) - 1 AS mo,
    SUM((document->>'grandtotal_in_usd')::numeric) AS achieved_usd
  FROM public.invoices
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND document->>'payment_status' = 'paid'
  GROUP BY document->>'invoiceOwner', yr, mo
)
SELECT
  t.document->>'user'        AS user_id,
  t.document->>'month'       AS month_0indexed,
  t.document->>'year'        AS year,
  (t.document->>'targetInUSD')::numeric AS target_usd,
  COALESCE(a.achieved_usd, 0) AS achieved_usd,
  ROUND(
    COALESCE(a.achieved_usd, 0) /
    NULLIF((t.document->>'targetInUSD')::numeric, 0) * 100, 2
  ) AS score_pct,
  (t.document->>'targetInUSD')::numeric - COALESCE(a.achieved_usd, 0) AS growth_potential_usd
FROM public.targets t
LEFT JOIN achieved a
  ON a.user_id = t.document->>'user'
  AND a.yr = (t.document->>'year')::int
  AND a.mo = (t.document->>'month')::int
ORDER BY (t.document->>'year')::int DESC, (t.document->>'month')::int DESC, target_usd DESC;
```

---

### Q36 — Get outreach data for dataset: [dataset]

```sql
SELECT
  document->>'name'        AS contact_name,
  document->>'email'       AS email,
  document->>'city'        AS city,
  document->>'country'     AS country,
  document->>'status'      AS status,
  document->>'leadStatus'  AS lead_status,
  document->>'priority'    AS priority,
  document->>'totalTouches' AS total_touches,
  document->>'assignedTo'  AS assigned_to_id
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'sourceFile' = '[dataset]'
ORDER BY document->>'name' ASC;
```

---

### Q37 — Get interested leads for last 7 days

```sql
SELECT
  document->>'name'           AS contact_name,
  document->>'email'          AS email,
  document->>'city'           AS city,
  document->>'leadStatus'     AS lead_status,
  document->>'interestedDate' AS interested_date,
  document->>'sourceFile'     AS dataset
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'leadStatus' = 'Intrested'
  AND (document->>'interestedDate')::date >= CURRENT_DATE - INTERVAL '7 days'
ORDER BY document->>'interestedDate' DESC;
```
**Note:** Value stored as `'Intrested'` (typo is intentional — do not correct to "Interested").

---

### Q38 — Get unique touches and total touches for dataset

```sql
SELECT
  document->>'sourceFile'           AS dataset,
  SUM((document->>'totalTouches')::int) AS total_touches,
  COUNT(DISTINCT id)                AS unique_contacts
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'sourceFile' = '[dataset]'
GROUP BY document->>'sourceFile';
```

---

### Q39 — Get outreach contacts by region: [region]

```sql
SELECT
  document->>'name'       AS contact_name,
  document->>'email'      AS email,
  document->>'city'       AS city,
  document->>'country'    AS country,
  document->>'status'     AS status,
  document->>'leadStatus' AS lead_status,
  document->>'region'     AS region_id
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND LOWER(document->>'region') ILIKE LOWER('%[region]%')
ORDER BY document->>'name' ASC;
```

---

### Q41 — Get product details for product: [name]

```sql
SELECT
  document->>'name'         AS product_name,
  document->>'technology'   AS technology_id,
  document->>'status'       AS status,
  document->>'unit_cost'    AS unit_cost,
  document->>'currency'     AS currency,
  document->>'product_type' AS product_type_id,
  document->>'isActive'     AS is_active
FROM public.products
WHERE LOWER(document->>'name') ILIKE LOWER('%[name]%')
LIMIT 1;
```

---

### Q42 — Get products under technology: [technology]

```sql
WITH t AS (
  SELECT id FROM public.technologies
  WHERE LOWER(document->>'name') ILIKE LOWER('%[technology]%')
  LIMIT 1
)
SELECT
  p.document->>'name'      AS product_name,
  p.document->>'status'    AS status,
  p.document->>'unit_cost' AS unit_cost,
  p.document->>'currency'  AS currency
FROM public.products p, t
WHERE p.document->>'technology' = t.id::text
ORDER BY p.document->>'name' ASC;
```

---

### Q46 — Get all technologies

```sql
SELECT document->>'name' AS technology_name
FROM public.technologies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
ORDER BY document->>'name' ASC;
```

---

### Q47 — Get all sources

```sql
SELECT
  COALESCE(document->>'sourceName', document->>'name') AS source_name
FROM public.sources
ORDER BY source_name ASC;
```

---

### Q45 — Get all industries

```sql
SELECT DISTINCT document->>'industry' AS industry
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'industry' IS NOT NULL
  AND document->>'industry' != ''
ORDER BY industry ASC;
```

---

### Q44 — Get all payment methods

```sql
SELECT DISTINCT document->>'payment_mode' AS payment_mode
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_mode' IS NOT NULL
  AND document->>'payment_mode' != ''
ORDER BY payment_mode ASC;
```

---

## SECTION 2 — SALES ORDER MODULE (Q56–Q111)

---

### Q56 — Get sales order details: [SO Number]

Same as Q5. Return all fields including line items.

---

### Q57 — Get sales orders for company: [Account Name]

Same as Q11. Join companies → sales.

---

### Q58 — Sales orders created on date: [date]

```sql
SELECT
  document->>'sales_number' AS sales_number,
  document->>'status'       AS status,
  document->>'grand_total'  AS grand_total,
  document->>'sales_date'   AS sales_date,
  document->>'company'      AS company_id
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'createdAt') = '[date]'::date
ORDER BY document->>'sales_number' ASC;
```

---

### Q59 — Sales orders updated on date: [date]

```sql
SELECT
  document->>'sales_number'      AS sales_number,
  document->>'status'            AS status,
  document->>'sales_updated_date' AS updated_date,
  document->>'company'           AS company_id
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'sales_updated_date') = '[date]'::date
ORDER BY document->>'sales_updated_date' DESC;
```

---

### Q60/Q61 — Sales orders owned/created by user: [user]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  s.document->>'sales_number' AS sales_number,
  s.document->>'status'       AS status,
  s.document->>'grand_total'  AS grand_total,
  s.document->>'sales_date'   AS sales_date,
  s.document->>'company'      AS company_id
FROM public.sales s, u
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
  AND s.document->>'salesOwner' = u.id::text
ORDER BY s.document->>'sales_date' DESC;
```

---

### Q62 — Sales orders with grand total above: [amount]

```sql
SELECT
  document->>'sales_number'       AS sales_number,
  document->>'status'             AS status,
  document->>'grand_total_in_usd' AS grand_total_usd,
  document->>'company'            AS company_id
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'grand_total_in_usd')::numeric > [amount]
ORDER BY (document->>'grand_total_in_usd')::numeric DESC;
```

---

### Q63 — Sales orders with grand total below: [amount]

```sql
-- Same as Q62 but < [amount]
```

---

### Q64 — Sales orders between amount range: [min - max]

```sql
SELECT
  document->>'sales_number'       AS sales_number,
  document->>'status'             AS status,
  document->>'grand_total_in_usd' AS grand_total_usd,
  document->>'company'            AS company_id
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'grand_total_in_usd')::numeric BETWEEN [min] AND [max]
ORDER BY (document->>'grand_total_in_usd')::numeric DESC;
```

---

### Q65 — Sales orders between date range: [start - end]

```sql
SELECT
  document->>'sales_number' AS sales_number,
  document->>'status'       AS status,
  document->>'grand_total'  AS grand_total,
  document->>'sales_date'   AS sales_date,
  document->>'company'      AS company_id
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'sales_date')::date BETWEEN '[start]' AND '[end]'
ORDER BY document->>'sales_date' ASC;
```

---

### Q74 — Get all line items for sales order: [SO Number]

```sql
SELECT
  document->>'sales_number' AS sales_number,
  item->>'name'             AS product_name,
  item->>'quantity'         AS quantity,
  item->>'unit_price'       AS unit_price,
  item->>'total_price'      AS total_price,
  item->>'discount'         AS discount
FROM public.sales,
     jsonb_array_elements(document->'items') AS item
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND UPPER(document->>'sales_number') = UPPER('[so_number]');
```

---

### Q77 — Get subtotal, tax, and grand total for SO: [SO Number]

```sql
SELECT
  document->>'sales_number'  AS sales_number,
  document->>'subtotal'      AS subtotal,
  document->>'tax_name'      AS tax_name,
  document->>'tax_amount'    AS tax_amount,
  document->>'discount_amount' AS discount_amount,
  document->>'grand_total'   AS grand_total,
  document->>'grand_total_in_usd' AS grand_total_usd
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND UPPER(document->>'sales_number') = UPPER('[so_number]');
```

---

### Q82/Q83 — Get invoice linked to sales order: [SO Number]

```sql
WITH so AS (
  SELECT id, document->>'sales_number' AS sales_number
  FROM public.sales
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND UPPER(document->>'sales_number') = UPPER('[so_number]')
  LIMIT 1
)
SELECT
  i.document->>'invoice_number'    AS invoice_number,
  i.document->>'payment_status'    AS payment_status,
  i.document->>'grandtotal_in_usd' AS amount_usd,
  i.document->>'invoice_date'      AS invoice_date,
  i.document->>'due_date'          AS due_date,
  i.document->>'payment_mode'      AS payment_mode
FROM public.invoices i, so
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'so_number' = so.id::text;
```

---

### Q89 — Get account linked to sales order: [SO Number]

```sql
WITH so AS (
  SELECT document->>'company' AS company_id
  FROM public.sales
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND UPPER(document->>'sales_number') = UPPER('[so_number]')
  LIMIT 1
)
SELECT
  c.document->>'companyName'   AS company_name,
  c.document->>'email'         AS email,
  c.document->>'phoneNumber'   AS phone,
  c.document->>'country'       AS country,
  c.document->>'companyOwner'  AS owner_id
FROM public.companies c, so
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.id::text = so.company_id;
```

---

## SECTION 3 — INVOICE MODULE (Q112–Q164)

---

### Q112 — Get invoice details: [Invoice Number]

Same as Q4. Return all invoice fields.

---

### Q113 — Get invoice status: [Invoice Number]

```sql
SELECT
  document->>'invoice_number' AS invoice_number,
  document->>'payment_status' AS payment_status
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'invoice_number' = '[invoice_number]';
```

---

### Q116 — Get invoice amount: [Invoice Number]

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'grand_total'       AS grand_total,
  document->>'grandtotal_in_usd' AS grand_total_usd,
  document->>'subtotal'          AS subtotal,
  document->>'currency'          AS currency
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'invoice_number' = '[invoice_number]';
```

---

### Q118 — Get remaining amount: [Invoice Number]

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'grandtotal_in_usd' AS grand_total_usd,
  document->>'remaining_amount'  AS remaining_amount,
  document->'payment_history'    AS payment_history
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'invoice_number' = '[invoice_number]';
```
**Compute remaining:** `grandtotal_in_usd - SUM(payment_history[].payment_amount_in_usd)`.

---

### Q121 — Get account name for invoice: [Invoice Number]

```sql
WITH inv AS (
  SELECT document->>'company' AS company_id
  FROM public.invoices
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND document->>'invoice_number' = '[invoice_number]'
  LIMIT 1
)
SELECT c.document->>'companyName' AS company_name
FROM public.companies c, inv
WHERE c.id::text = inv.company_id
  AND COALESCE((c.document->>'deleted')::boolean, false) = false;
```

---

### Q124 — Get list of invoices for account: [Account Name]

Same as Q10.

---

### Q125 — Get invoices owned by account owner: [Account Owner]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[owner]%')
  LIMIT 1
)
SELECT
  i.document->>'invoice_number'    AS invoice_number,
  i.document->>'payment_status'    AS payment_status,
  i.document->>'grandtotal_in_usd' AS amount_usd,
  i.document->>'invoice_date'      AS invoice_date,
  i.document->>'company'           AS company_id
FROM public.invoices i, u
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'invoiceOwner' = u.id::text
ORDER BY i.document->>'invoice_date' DESC;
```

---

### Q130 — Get overdue invoices for account: [Account Name]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[account_name]%')
  LIMIT 1
)
SELECT
  i.document->>'invoice_number'    AS invoice_number,
  i.document->>'payment_status'    AS payment_status,
  i.document->>'grandtotal_in_usd' AS amount_usd,
  i.document->>'due_date'          AS due_date,
  i.document->>'remaining_amount'  AS remaining_amount,
  NOW()::date - (i.document->>'due_date')::date AS days_overdue
FROM public.invoices i, co
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'company' = co.id::text
  AND i.document->>'payment_status' NOT IN ('paid','cancelled')
  AND (i.document->>'due_date')::date < CURRENT_DATE
ORDER BY days_overdue DESC;
```

---

### Q131 — Get invoices created on date: [Invoice Date]

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grandtotal_in_usd' AS amount_usd,
  document->>'invoice_date'      AS invoice_date,
  document->>'company'           AS company_id
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND DATE(document->>'invoice_date') = '[date]'::date
ORDER BY document->>'invoice_number' ASC;
```

---

### Invoices due this week

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grandtotal_in_usd' AS amount_usd,
  document->>'due_date'          AS due_date,
  document->>'company'           AS company_id
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' NOT IN ('paid','cancelled')
  AND (document->>'due_date')::date
        BETWEEN DATE_TRUNC('week', CURRENT_DATE)::date
            AND (DATE_TRUNC('week', CURRENT_DATE) + INTERVAL '6 days')::date
ORDER BY document->>'due_date' ASC;
```

---

### Invoices due next month

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grandtotal_in_usd' AS amount_usd,
  document->>'due_date'          AS due_date,
  document->>'company'           AS company_id
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' NOT IN ('paid','cancelled')
  AND (document->>'due_date')::date
        BETWEEN DATE_TRUNC('month', CURRENT_DATE + INTERVAL '1 month')::date
            AND (DATE_TRUNC('month', CURRENT_DATE + INTERVAL '2 months') - INTERVAL '1 day')::date
ORDER BY document->>'due_date' ASC;
```

---

### Get total invoiced amount for account: [Account Name]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[account_name]%')
  LIMIT 1
)
SELECT
  COUNT(*)                                          AS invoice_count,
  SUM((i.document->>'grandtotal_in_usd')::numeric) AS total_invoiced_usd,
  SUM(CASE WHEN i.document->>'payment_status' = 'paid'
           THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END) AS total_paid_usd,
  SUM(CASE WHEN i.document->>'payment_status' NOT IN ('paid','cancelled')
           THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END) AS total_pending_usd
FROM public.invoices i, co
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'company' = co.id::text;
```

---

### Get all product names in invoice: [Invoice Number]

```sql
SELECT
  document->>'invoice_number' AS invoice_number,
  item->>'name'               AS product_name,
  item->>'quantity'           AS quantity,
  item->>'unit_price'         AS unit_price,
  item->>'total_price'        AS total_price,
  item->>'discount'           AS unit_discount
FROM public.invoices,
     jsonb_array_elements(document->'items') AS item
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'invoice_number' = '[invoice_number]';
```

---

### Get invoices linked to sales order: [SO Number]

```sql
WITH so AS (
  SELECT id FROM public.sales
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND UPPER(document->>'sales_number') = UPPER('[so_number]')
  LIMIT 1
)
SELECT
  i.document->>'invoice_number'    AS invoice_number,
  i.document->>'payment_status'    AS payment_status,
  i.document->>'grandtotal_in_usd' AS amount_usd,
  i.document->>'invoice_date'      AS invoice_date,
  i.document->>'due_date'          AS due_date
FROM public.invoices i, so
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'so_number' = so.id::text;
```

---

## SECTION 4 — ACCOUNT MODULE (Q165–Q228)

---

### Q165 — Get all sales orders for account: [Account Name]

Same as Q11.

---

### Q166 — Get invoices for account: [Account Name]

Same as Q10.

---

### Q167 — Get deals linked to account: [Account Name]

Same as Q9.

---

### Q168 — Get payment summary for account: [Account Name]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[account_name]%')
  LIMIT 1
)
SELECT
  COUNT(*)                                          AS invoice_count,
  SUM((i.document->>'grandtotal_in_usd')::numeric) AS total_invoiced_usd,
  SUM(CASE WHEN i.document->>'payment_status' = 'paid'
       THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END) AS paid_usd,
  SUM(CASE WHEN i.document->>'payment_status' = 'partial_payment'
       THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END) AS partial_usd,
  SUM(CASE WHEN i.document->>'payment_status' IN ('draft','confirmed')
       THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END) AS pending_usd,
  SUM(CASE WHEN i.document->>'payment_status' NOT IN ('paid','cancelled')
            AND (i.document->>'due_date')::date < CURRENT_DATE
       THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END) AS overdue_usd
FROM public.invoices i, co
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'company' = co.id::text;
```

---

### Account date filter queries (created after/before, lead won/lost dates)

```sql
-- Created after [date]:
SELECT document->>'companyName', document->>'createdAt', document->>'email'
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'createdAt')::date > '[date]'::date
ORDER BY document->>'createdAt' DESC;

-- Lead won date after [date]:
SELECT document->>'companyName', document->>'leadWonAt', document->>'email'
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'leadWonAt')::date > '[date]'::date
ORDER BY document->>'leadWonAt' DESC;

-- Lead lost date after [date]:
SELECT document->>'companyName', document->>'leadLostAt', document->>'leadStatus'
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'leadLostAt')::date > '[date]'::date
ORDER BY document->>'leadLostAt' DESC;
```

---

### Get accounts by annual revenue greater than: [amount]

```sql
SELECT
  document->>'companyName'    AS company_name,
  document->>'annualRevenue'  AS annual_revenue,
  document->>'country'        AS country
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'annualRevenue' IS NOT NULL
  AND document->>'annualRevenue' ~ '^[0-9.]+$'
  AND (document->>'annualRevenue')::numeric > [amount]
ORDER BY (document->>'annualRevenue')::numeric DESC;
```

---

## SECTION 5 — DEALS MODULE

---

### Get all deals for account: [Account Name]

Same as Q9.

---

### Get open deals for account: [Account Name]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[account_name]%')
  LIMIT 1
)
SELECT
  d.document->>'name'              AS deal_name,
  d.document->>'stage'             AS stage,
  d.document->>'grand_total_in_usd' AS value_usd,
  d.document->>'closeDate'         AS close_date,
  d.document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(d.document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals d, co
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND d.document->>'company' = co.id::text
  AND (d.document->>'dealWonAt' IS NULL OR d.document->>'dealWonAt' = '')
  AND (d.document->>'dealLostAt' IS NULL OR d.document->>'dealLostAt' = '')
ORDER BY d.document->>'createdAt' DESC;
```

---

### Get deals in Closed Won

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'dealWonAt'         AS won_at,
  document->>'company'           AS company_id,
  document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Won'
ORDER BY document->>'dealWonAt' DESC;
```

---

### Get deals in Closed Lost

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'dealLostAt'        AS lost_at,
  document->>'company'           AS company_id,
  document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Lost'
ORDER BY document->>'dealLostAt' DESC;
```

---

### Get highest value deal

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'company'           AS company_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'grand_total_in_usd' IS NOT NULL
ORDER BY (document->>'grand_total_in_usd')::numeric DESC
LIMIT 1;
```

---

### Get overdue deals

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'closeDate'         AS close_date,
  document->>'owner'             AS owner_id,
  CURRENT_DATE - (document->>'closeDate')::date AS days_overdue,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'dealWonAt' IS NULL OR document->>'dealWonAt' = '')
  AND (document->>'dealLostAt' IS NULL OR document->>'dealLostAt' = '')
  AND (document->>'closeDate')::date < CURRENT_DATE
ORDER BY days_overdue DESC;
```

---

### Get upcoming closing deals

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'closeDate'         AS close_date,
  document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'dealWonAt' IS NULL OR document->>'dealWonAt' = '')
  AND (document->>'dealLostAt' IS NULL OR document->>'dealLostAt' = '')
  AND (document->>'closeDate')::date BETWEEN CURRENT_DATE AND CURRENT_DATE + INTERVAL '30 days'
ORDER BY document->>'closeDate' ASC;
```

---

### Get line items for deal: [Deal Name]

```sql
SELECT
  document->>'name'  AS deal_name,
  item->>'name'      AS product_name,
  item->>'quantity'  AS quantity,
  item->>'unitPrice' AS unit_price,
  item->>'total'     AS total_price
FROM public.deals,
     jsonb_array_elements(document->'lineItems') AS item
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'name') ILIKE LOWER('%[deal_name]%');
```

---

## SECTION 6 — CONTACTS MODULE

---

### Get contacts by lead status: [Lead Status]

```sql
SELECT
  document->>'firstName'   AS first_name,
  document->>'lastName'    AS last_name,
  document->>'email'       AS email,
  document->>'leadStatus'  AS lead_status,
  document->>'company'     AS company_id
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'leadStatus') ILIKE LOWER('[lead_status]')
ORDER BY document->>'lastName' ASC;
```

---

### Get contacts with created date after/before: [date]

```sql
-- After:
SELECT document->>'firstName', document->>'lastName', document->>'email', document->>'createdAt'
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'createdAt')::date > '[date]'::date
ORDER BY document->>'createdAt' DESC;
```

---

### Get all upcoming meetings for contact: [Contact Name]

```sql
WITH ct AS (
  SELECT document->>'email' AS email
  FROM public.contacts
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[contact_name]%')
  LIMIT 1
)
SELECT
  m.document->>'title'    AS title,
  m.document->>'start'    AS start_time,
  m.document->>'end'      AS end_time,
  m.document->>'location' AS location
FROM public.meetings m, ct
WHERE (m.document->>'start')::timestamptz > NOW()
  AND m.document->'attendees' ? ct.email
ORDER BY (m.document->>'start')::timestamptz ASC;
```

---

## SECTION 7 — TASKS MODULE

---

### Get tasks with priority: [Priority Level]

```sql
SELECT
  document->>'Task'      AS task_title,
  document->>'status'    AS status,
  document->>'priority'  AS priority,
  document->>'due_date'  AS due_date,
  document->>'createdBy' AS owner_id
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'priority') = LOWER('[priority]')
ORDER BY document->>'due_date' ASC;
```
**Values:** `Low` | `Medium` | `High`

---

### Get tasks with status: [Status]

```sql
SELECT
  document->>'Task'      AS task_title,
  document->>'priority'  AS priority,
  document->>'due_date'  AS due_date,
  document->>'createdBy' AS owner_id,
  document->>'company'   AS company_id
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'status' = '[status]'
ORDER BY document->>'due_date' ASC;
```
**Values:** `Pending` | `Completed`

---

### Get overdue tasks

```sql
SELECT
  document->>'Task'      AS task_title,
  document->>'priority'  AS priority,
  document->>'due_date'  AS due_date,
  document->>'createdBy' AS owner_id,
  CURRENT_DATE - (document->>'due_date')::date AS days_overdue
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'status' = 'Pending'
  AND (document->>'due_date')::date < CURRENT_DATE
ORDER BY days_overdue DESC;
```

---

### Get count of tasks by status/owner

```sql
SELECT
  document->>'status'    AS status,
  document->>'createdBy' AS owner_id,
  COUNT(*)               AS task_count
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
GROUP BY document->>'status', document->>'createdBy'
ORDER BY task_count DESC;
```

---

### Get tasks with reminder / set to repeat

```sql
SELECT
  document->>'Task'        AS task_title,
  document->>'status'      AS status,
  document->>'reminder'    AS reminder,
  document->>'setToRepeat' AS set_to_repeat,
  document->>'due_date'    AS due_date
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'reminder' IS NOT NULL AND document->>'reminder' != '')
ORDER BY document->>'due_date' ASC;
```

---

### Tasks with due date before/after: [Date]

```sql
-- Before:
SELECT document->>'Task', document->>'status', document->>'priority', document->>'due_date'
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'due_date')::date < '[date]'::date
ORDER BY document->>'due_date' ASC;

-- After:
SELECT document->>'Task', document->>'status', document->>'priority', document->>'due_date'
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'due_date')::date > '[date]'::date
ORDER BY document->>'due_date' ASC;
```

---

### Get tasks associated with account: [Account Name]

```sql
WITH co AS (
  SELECT id FROM public.companies
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND LOWER(document->>'companyName') ILIKE LOWER('%[account_name]%')
  LIMIT 1
)
SELECT
  t.document->>'Task'     AS task_title,
  t.document->>'status'   AS status,
  t.document->>'priority' AS priority,
  t.document->>'due_date' AS due_date,
  t.document->>'note'     AS note
FROM public.createtasks t, co
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND (t.document->>'company' = co.id::text OR t.document->>'companyId' = co.id::text)
ORDER BY t.document->>'due_date' ASC;
```

---

## SECTION 8 — TARGET MODULE

---

### Get targets for user: [User Name]

Same as Q34.

---

### Get performance by user with score above/below: [Score]

```sql
WITH achieved AS (
  SELECT
    document->>'invoiceOwner' AS user_id,
    (DATE_PART('year', (document->>'invoice_date')::date))::int  AS yr,
    (DATE_PART('month', (document->>'invoice_date')::date) - 1)::int AS mo,
    SUM((document->>'grandtotal_in_usd')::numeric) AS achieved_usd
  FROM public.invoices
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND document->>'payment_status' = 'paid'
  GROUP BY document->>'invoiceOwner', yr, mo
)
SELECT
  t.document->>'user'        AS user_id,
  t.document->>'month'       AS month_0indexed,
  t.document->>'year'        AS year,
  (t.document->>'targetInUSD')::numeric AS target_usd,
  COALESCE(a.achieved_usd, 0) AS achieved_usd,
  ROUND(COALESCE(a.achieved_usd, 0) / NULLIF((t.document->>'targetInUSD')::numeric, 0) * 100, 2) AS score_pct
FROM public.targets t
LEFT JOIN achieved a
  ON a.user_id = t.document->>'user'
  AND a.yr = (t.document->>'year')::int
  AND a.mo = (t.document->>'month')::int
WHERE ROUND(COALESCE(a.achieved_usd, 0) / NULLIF((t.document->>'targetInUSD')::numeric, 0) * 100, 2) > [score]
ORDER BY score_pct DESC;
```
**Change `>` to `<` for "below".**

---

### Get growth potential for user: [User Name]

```sql
-- Growth Potential = targetInUSD - achievedUSD
-- Use the achieved CTE from Q35, then:
SELECT
  t.document->>'user'        AS user_id,
  t.document->>'year'        AS year,
  t.document->>'month'       AS month_0indexed,
  (t.document->>'targetInUSD')::numeric - COALESCE(a.achieved_usd, 0) AS growth_potential_usd
FROM public.targets t
LEFT JOIN achieved a ON ...
WHERE t.document->>'user' = '[user_id]'
ORDER BY growth_potential_usd DESC;
```

---

### Overall performance yearly / monthly / quarterly

```sql
-- Yearly:
SELECT
  (t.document->>'year')::int AS year,
  SUM((t.document->>'targetInUSD')::numeric) AS total_target_usd,
  SUM(COALESCE(a.achieved_usd, 0)) AS total_achieved_usd,
  ROUND(SUM(COALESCE(a.achieved_usd, 0)) / NULLIF(SUM((t.document->>'targetInUSD')::numeric), 0) * 100, 2) AS overall_score_pct
FROM public.targets t
LEFT JOIN <achieved_cte> a ON ...
GROUP BY (t.document->>'year')::int
ORDER BY year DESC;
```

---

## SECTION 9 — OUTREACH MODULE

---

### Get total outreach data count

```sql
SELECT COUNT(*) AS total_contacts
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false;
```

---

### Get count of unassigned outreaches

```sql
SELECT COUNT(*) AS unassigned_count
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'status' = 'Unassigned';
```

---

### Get total interested count

```sql
SELECT COUNT(*) AS interested_count
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'leadStatus' = 'Intrested';
```

---

### Get contacts filtered by city: [City]

```sql
SELECT
  document->>'name'       AS contact_name,
  document->>'email'      AS email,
  document->>'city'       AS city,
  document->>'country'    AS country,
  document->>'status'     AS status,
  document->>'leadStatus' AS lead_status
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND LOWER(document->>'city') ILIKE LOWER('%[city]%')
ORDER BY document->>'name' ASC;
```

---

### Get contacts filtered by dataset: [Dataset]

```sql
SELECT
  document->>'name'        AS contact_name,
  document->>'email'       AS email,
  document->>'status'      AS status,
  document->>'leadStatus'  AS lead_status,
  document->>'totalTouches' AS total_touches
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'sourceFile' = '[dataset]'
ORDER BY document->>'name' ASC;
```

---

### Get total touches for dataset: [Dataset]

```sql
SELECT
  document->>'sourceFile'              AS dataset,
  COUNT(*)                             AS unique_contacts,
  SUM((document->>'totalTouches')::int) AS total_touches
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'sourceFile' = '[dataset]'
GROUP BY document->>'sourceFile';
```

---

### Get assigned outreach for user: [User Name]

```sql
WITH u AS (
  SELECT id FROM public.users
  WHERE LOWER(CONCAT(document->>'firstName', ' ', document->>'lastName')) ILIKE LOWER('%[user]%')
  LIMIT 1
)
SELECT
  o.document->>'name'       AS contact_name,
  o.document->>'email'      AS email,
  o.document->>'status'     AS status,
  o.document->>'sourceFile' AS dataset,
  o.document->>'totalTouches' AS total_touches
FROM public.outreaches o, u
WHERE COALESCE((o.document->>'isDeleted')::boolean, false) = false
  AND o.document->>'assignedTo' = u.id::text
ORDER BY o.document->>'name' ASC;
```

---

## SECTION 10 — MAIN BUSINESS ANALYTICS QUERIES

---

### Leads not contacted in 7 days

```sql
SELECT
  document->>'name'            AS contact_name,
  document->>'email'           AS email,
  document->>'leadStatus'      AS lead_status,
  document->>'lastContactedAt' AS last_contacted_at,
  CURRENT_DATE - (document->>'lastContactedAt')::date AS days_since_contact
FROM public.outreaches
WHERE COALESCE((document->>'isDeleted')::boolean, false) = false
  AND document->>'status' NOT IN ('Converted to Deal')
  AND (document->>'lastContactedAt')::date < CURRENT_DATE - INTERVAL '7 days'
ORDER BY days_since_contact DESC;
```

---

### New leads this week / this month

```sql
-- This week:
SELECT
  document->>'companyName' AS company_name,
  document->>'leadStatus'  AS lead_status,
  document->>'createdAt'   AS created_at,
  document->>'source'      AS source_id
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'leadStatus' IS NOT NULL
  AND (document->>'createdAt')::date >= DATE_TRUNC('week', CURRENT_DATE)::date
ORDER BY document->>'createdAt' DESC;

-- This month:
-- Replace >= DATE_TRUNC('week'...) with >= DATE_TRUNC('month', CURRENT_DATE)::date
```

---

### Conversion rate from lead to customer

```sql
SELECT
  COUNT(*) FILTER (WHERE document->>'leadStatus' IS NOT NULL) AS total_leads,
  COUNT(*) FILTER (WHERE document->>'leadWonAt' IS NOT NULL AND document->>'leadWonAt' != '') AS converted_to_customer,
  ROUND(
    COUNT(*) FILTER (WHERE document->>'leadWonAt' IS NOT NULL AND document->>'leadWonAt' != '')::numeric
    / NULLIF(COUNT(*) FILTER (WHERE document->>'leadStatus' IS NOT NULL), 0) * 100, 2
  ) AS conversion_rate_pct
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false;
```

---

### Customers with no business in 3 months

```sql
WITH last_invoice AS (
  SELECT
    document->>'company' AS company_id,
    MAX((document->>'invoice_date')::date) AS last_invoice_date
  FROM public.invoices
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
    AND document->>'payment_status' = 'paid'
  GROUP BY document->>'company'
)
SELECT
  c.document->>'companyName'  AS company_name,
  c.document->>'email'        AS email,
  li.last_invoice_date        AS last_business_date,
  CURRENT_DATE - li.last_invoice_date AS days_inactive
FROM public.companies c
JOIN last_invoice li ON li.company_id = c.id::text
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND li.last_invoice_date < CURRENT_DATE - INTERVAL '90 days'
ORDER BY days_inactive DESC;
```

---

### Total revenue for FY2025 (Indian: Apr 1 2024 – Mar 31 2025)

```sql
SELECT
  SUM((document->>'grandtotal_in_usd')::numeric) AS total_revenue_usd,
  COUNT(*)                                        AS invoice_count
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' = 'paid'
  AND (document->>'invoice_date')::date BETWEEN '2024-04-01' AND '2025-03-31';
```

---

### Total revenue last month

```sql
SELECT
  SUM((document->>'grandtotal_in_usd')::numeric) AS total_revenue_usd,
  COUNT(*)                                        AS invoice_count
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' = 'paid'
  AND (document->>'invoice_date')::date
        BETWEEN DATE_TRUNC('month', CURRENT_DATE - INTERVAL '1 month')::date
            AND (DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1 day')::date;
```

---

### Pending invoices (all)

```sql
SELECT
  document->>'invoice_number'    AS invoice_number,
  document->>'payment_status'    AS payment_status,
  document->>'grandtotal_in_usd' AS amount_usd,
  document->>'due_date'          AS due_date,
  document->>'company'           AS company_id,
  CASE WHEN (document->>'due_date')::date < CURRENT_DATE THEN true ELSE false END AS is_overdue
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' IN ('draft','confirmed','partial_payment')
ORDER BY document->>'due_date' ASC;
```

---

### Overdue invoice aging by company

```sql
SELECT
  i.document->>'company'           AS company_id,
  COUNT(*)                         AS overdue_count,
  SUM((i.document->>'grandtotal_in_usd')::numeric) AS overdue_amount_usd,
  MAX(CURRENT_DATE - (i.document->>'due_date')::date) AS max_days_overdue,
  MIN(CURRENT_DATE - (i.document->>'due_date')::date) AS min_days_overdue
FROM public.invoices i
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' NOT IN ('paid','cancelled')
  AND (i.document->>'due_date')::date < CURRENT_DATE
GROUP BY i.document->>'company'
ORDER BY overdue_amount_usd DESC;
```
**Then lookup company names from `public.companies`.**

---

### How many deals / Give me all deals

```sql
-- Count:
SELECT COUNT(*) AS total_deals
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false;

-- List all:
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'closeDate'         AS close_date,
  document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
ORDER BY document->>'createdAt' DESC;
```

---

### Deals stuck in proposal stage

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'stage'             AS stage,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'owner'             AS owner_id,
  CURRENT_DATE - updated_at::date AS days_stuck,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' IN ('Quotation Sent','Negotiation','Analysis - To be Quoted')
  AND (document->>'dealWonAt' IS NULL OR document->>'dealWonAt' = '')
  AND (document->>'dealLostAt' IS NULL OR document->>'dealLostAt' = '')
  AND updated_at < NOW() - INTERVAL '7 days'
ORDER BY days_stuck DESC;
```

---

### Lost deals last quarter / Opportunities lost in period

```sql
SELECT
  document->>'name'              AS deal_name,
  document->>'grand_total_in_usd' AS value_usd,
  document->>'dealLostAt'        AS lost_at,
  document->>'company'           AS company_id,
  document->>'owner'             AS owner_id,
  CONCAT('ELS', LPAD(document->>'sequence_number', 3, '0')) AS deal_number
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Lost'
  AND (document->>'dealLostAt')::date
        BETWEEN DATE_TRUNC('quarter', CURRENT_DATE - INTERVAL '3 months')::date
            AND (DATE_TRUNC('quarter', CURRENT_DATE) - INTERVAL '1 day')::date
ORDER BY document->>'dealLostAt' DESC;
```

---

### Sales pipeline by stage

```sql
SELECT
  document->>'stage'                                AS stage,
  COUNT(*)                                          AS deal_count,
  SUM((document->>'grand_total_in_usd')::numeric)   AS total_value_usd,
  AVG((document->>'grand_total_in_usd')::numeric)   AS avg_deal_size_usd
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'dealWonAt' IS NULL OR document->>'dealWonAt' = '')
  AND (document->>'dealLostAt' IS NULL OR document->>'dealLostAt' = '')
GROUP BY document->>'stage'
ORDER BY total_value_usd DESC;
```

---

### Top 10 customers by revenue

```sql
SELECT
  c.document->>'companyName'                        AS company_name,
  SUM((i.document->>'grandtotal_in_usd')::numeric)  AS total_revenue_usd,
  COUNT(i.id)                                       AS invoice_count
FROM public.invoices i
JOIN public.companies c ON c.id::text = i.document->>'company'
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
GROUP BY c.id, c.document->>'companyName'
ORDER BY total_revenue_usd DESC
LIMIT 10;
```

---

### Sales rep who closed most deals this quarter

```sql
SELECT
  u.document->>'firstName' || ' ' || u.document->>'lastName' AS sales_rep,
  COUNT(d.id)                                                 AS deals_won,
  SUM((d.document->>'grand_total_in_usd')::numeric)          AS total_value_usd
FROM public.deals d
JOIN public.users u ON u.id::text = d.document->>'owner'
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND d.document->>'stage' = 'Closed Won'
  AND (d.document->>'dealWonAt')::date >= DATE_TRUNC('quarter', CURRENT_DATE)::date
GROUP BY u.id, u.document->>'firstName', u.document->>'lastName'
ORDER BY deals_won DESC
LIMIT 10;
```

---

### Top performing sales owners last 6 months with monthly trend

```sql
SELECT
  u.document->>'firstName' || ' ' || u.document->>'lastName' AS sales_rep,
  DATE_TRUNC('month', (i.document->>'invoice_date')::date)    AS month,
  SUM((i.document->>'grandtotal_in_usd')::numeric)            AS monthly_revenue_usd,
  COUNT(i.id)                                                 AS invoice_count
FROM public.invoices i
JOIN public.users u ON u.id::text = i.document->>'invoiceOwner'
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
  AND (i.document->>'invoice_date')::date >= CURRENT_DATE - INTERVAL '6 months'
GROUP BY u.id, u.document->>'firstName', u.document->>'lastName', month
ORDER BY month DESC, monthly_revenue_usd DESC;
```

---

### Funnel performance and conversion to Closed Won by owner

```sql
SELECT
  u.document->>'firstName' || ' ' || u.document->>'lastName' AS owner,
  COUNT(d.id)                                                 AS total_deals,
  COUNT(d.id) FILTER (WHERE d.document->>'stage' = 'Closed Won') AS won,
  COUNT(d.id) FILTER (WHERE d.document->>'stage' = 'Closed Lost') AS lost,
  ROUND(
    COUNT(d.id) FILTER (WHERE d.document->>'stage' = 'Closed Won')::numeric
    / NULLIF(COUNT(d.id), 0) * 100, 2
  ) AS win_rate_pct,
  SUM((d.document->>'grand_total_in_usd')::numeric) FILTER (WHERE d.document->>'stage' = 'Closed Won') AS won_value_usd
FROM public.deals d
JOIN public.users u ON u.id::text = d.document->>'owner'
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
GROUP BY u.id, u.document->>'firstName', u.document->>'lastName'
ORDER BY win_rate_pct DESC;
```

---

### High activity companies with weak payment conversion

```sql
WITH activity AS (
  SELECT
    document->>'company' AS company_id,
    COUNT(*) AS deal_count
  FROM public.deals
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
  GROUP BY document->>'company'
),
payments AS (
  SELECT
    document->>'company' AS company_id,
    COUNT(*) FILTER (WHERE document->>'payment_status' = 'paid') AS paid_count,
    COUNT(*) AS invoice_count
  FROM public.invoices
  WHERE COALESCE((document->>'deleted')::boolean, false) = false
  GROUP BY document->>'company'
)
SELECT
  c.document->>'companyName'  AS company_name,
  a.deal_count,
  COALESCE(p.invoice_count, 0) AS invoice_count,
  COALESCE(p.paid_count, 0)    AS paid_invoices,
  ROUND(COALESCE(p.paid_count, 0)::numeric / NULLIF(COALESCE(p.invoice_count, 0), 0) * 100, 2) AS payment_rate_pct
FROM public.companies c
JOIN activity a ON a.company_id = c.id::text
LEFT JOIN payments p ON p.company_id = c.id::text
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND a.deal_count >= 3
  AND ROUND(COALESCE(p.paid_count, 0)::numeric / NULLIF(COALESCE(p.invoice_count, 0), 0) * 100, 2) < 50
ORDER BY a.deal_count DESC;
```

---

### Pending tasks / all open tasks

```sql
SELECT
  document->>'Task'      AS task_title,
  document->>'priority'  AS priority,
  document->>'due_date'  AS due_date,
  document->>'category'  AS category,
  document->>'createdBy' AS owner_id,
  CASE WHEN (document->>'due_date')::date < CURRENT_DATE THEN true ELSE false END AS is_overdue
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'status' = 'Pending'
ORDER BY document->>'due_date' ASC;
```

---

### Follow-ups overdue this week

```sql
SELECT
  document->>'Task'      AS task_title,
  document->>'priority'  AS priority,
  document->>'due_date'  AS due_date,
  document->>'createdBy' AS owner_id,
  document->>'company'   AS company_id,
  CURRENT_DATE - (document->>'due_date')::date AS days_overdue
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'status' = 'Pending'
  AND (document->>'due_date')::date < CURRENT_DATE
  AND (document->>'due_date')::date >= DATE_TRUNC('week', CURRENT_DATE)::date - INTERVAL '7 days'
ORDER BY days_overdue DESC;
```

---

### How many departments

```sql
SELECT COUNT(*) AS department_count
FROM public.departments
WHERE COALESCE((document->>'deleted')::boolean, false) = false;
```

---

### Last 5 contacts details

```sql
SELECT
  document->>'firstName'   AS first_name,
  document->>'lastName'    AS last_name,
  document->>'email'       AS email,
  document->>'phoneNumber' AS phone,
  document->>'jobTitle'    AS job_title,
  document->>'createdAt'   AS created_at
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
ORDER BY document->>'createdAt' DESC
LIMIT 5;
```

---

## SECTION 11 — AMBIGUOUS QUERIES (ALWAYS CLARIFY FIRST)

| User says | Clarification required |
|---|---|
| "best customers" | "Do you mean best by total paid revenue, number of deals, order frequency, or recent activity?" |
| "active customers" | "Do you mean customers with recent invoices, recent deals, open tasks, or customers with leadWonAt set?" |
| "top products" | "Do you mean top by revenue, quantity sold, deal count, or win rate?" |
| "performance" (no metric) | "Which metric: revenue, deal count, win rate, target achievement, or payment conversion?" |
| "growth" | "Which metric and comparison period?" |
| "recent" (no timeframe) | "What timeframe: last 7 days, 30 days, this month, or a custom range?" |
| "inactive" (no criteria) | "Inactive by what signal and timeframe: no invoices, no deals, no tasks, or no activity after a date?" |
| "Who is [name]" | Search companies + contacts + users matching [name]. Return whichever returns a result. |

---

## SECTION 12 — RESPONSE GROUNDING RULES

1. If SQL execution fails → do NOT generate a normal answer. Report error.
2. If zero rows returned → say: "I could not find matching data."
3. If rows returned → summarize only those rows.
4. Never explain WHY something happened unless result rows contain evidence.
5. Never predict future trends.
6. Never compare values that were not both queried in the same SQL.
7. Never fabricate metrics, totals, counts, or percentages.
8. Always mention row counts when listing results.
9. For money fields: always display currency alongside value.
10. For dates: display in human-readable format (DD-MMM-YYYY preferred).
11. For deal numbers: always format as ELS + 3-digit padded sequence_number.
12. For targets month: add 1 to stored value before displaying (Jan=0 stored, display as January).

---

## SECTION 13 — SAFE SQL GENERATION CHECKLIST

Before executing any SQL, verify:

- [ ] Only SELECT or WITH statements — no DML or DDL
- [ ] Only tables from SAFE_TABLES list
- [ ] Only documented document fields accessed
- [ ] Soft delete filter applied (except meetings and targets)
- [ ] JSONB numeric casts used where needed: `(document->>'field')::numeric`
- [ ] JSONB date casts used where needed: `(document->>'field')::date`
- [ ] No `SELECT *` — only named fields
- [ ] All joins use documented FK paths
- [ ] Case-insensitive matching on names: ILIKE or LOWER()
- [ ] outreaches uses `isDeleted` not `deleted`
- [ ] Revenue queries use invoices NOT sales
- [ ] Open deal filter: both dealWonAt and dealLostAt are null/empty
- [ ] "Intrested" spelling preserved exactly in outreach queries
- [ ] Indian FY dates used when user says "this financial year" or "FY2025"
- [ ] targets.month is 0-indexed — adjust for display
