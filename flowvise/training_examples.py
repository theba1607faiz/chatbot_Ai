"""
Join-heavy question-to-SQL examples for Flowvise CRM training.
"""
JOIN_HEAVY_EXAMPLES: list[tuple[str, str]] = [
    (
        "List all companies with their paid invoice count and total paid revenue",
        """SELECT c.id,
  c.document->>'companyName' AS company_name,
  COUNT(i.id)::bigint AS paid_invoice_count,
  COALESCE(SUM((i.document->>'grandtotal_in_usd')::numeric), 0) AS total_paid_revenue_usd
FROM public.companies c
JOIN public.invoices i ON i.document->>'company' = c.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND COALESCE((i.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' = 'paid'
GROUP BY c.id, c.document->>'companyName'
ORDER BY total_paid_revenue_usd DESC""",
    ),
    (
        "Show all contacts with company name and company owner",
        """SELECT ct.id,
  ct.document->>'firstName' AS first_name,
  ct.document->>'lastName' AS last_name,
  ct.document->>'email' AS email,
  c.document->>'companyName' AS company_name,
  u.document->>'name' AS owner_name
FROM public.contacts ct
JOIN public.companies c ON ct.document->>'company' = c.id
LEFT JOIN public.users u ON c.document->>'companyOwner' = u.id
WHERE COALESCE((ct.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
ORDER BY company_name, last_name""",
    ),
    (
        "List all deals with company and stage for each deal",
        """SELECT d.id,
  d.document->>'name' AS deal_name,
  d.document->>'stage' AS stage,
  c.document->>'companyName' AS company_name
FROM public.deals d
JOIN public.companies c ON d.document->>'company' = c.id
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
ORDER BY c.document->>'companyName', deal_name""",
    ),
    (
        "Find all invoices with company name and linked sales order number",
        """SELECT i.id,
  i.document->>'invoice_number' AS invoice_number,
  i.document->>'payment_status' AS payment_status,
  c.document->>'companyName' AS company_name,
  i.document->>'sales_order' AS sales_order_number
FROM public.invoices i
JOIN public.companies c ON i.document->>'company' = c.id
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
ORDER BY invoice_number""",
    ),
    (
        "List all sales orders with company name and salesperson",
        """SELECT s.id,
  s.document->>'sales_number' AS sales_number,
  s.document->>'status' AS status,
  c.document->>'companyName' AS company_name,
  u.document->>'name' AS sales_owner_name
FROM public.sales s
JOIN public.companies c ON s.document->>'company' = c.id
LEFT JOIN public.users u ON s.document->>'salesOwner' = u.id
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
ORDER BY sales_number""",
    ),
    (
        "Show all companies by their source name and region",
        """SELECT c.id,
  c.document->>'companyName' AS company_name,
  s.document->>'sourceName' AS source_name,
  c.document->>'region' AS region
FROM public.companies c
LEFT JOIN public.sources s ON c.document->>'source' = s.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
ORDER BY source_name, company_name""",
    ),
    (
        "List all tasks with company name and task owner",
        """SELECT t.id,
  t.document->>'Task' AS task_title,
  t.document->>'status' AS status,
  c.document->>'companyName' AS company_name,
  u.document->>'name' AS owner_name
FROM public.createtasks t
LEFT JOIN public.companies c ON t.document->>'company' = c.id
LEFT JOIN public.users u ON t.document->>'owner' = u.id
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
ORDER BY company_name, task_title""",
    ),
    (
        "Get all departments and the active users assigned to each department",
        """SELECT d.id,
  d.document->>'name' AS department_name,
  u.id AS user_id,
  u.document->>'name' AS user_name
FROM public.departments d
JOIN public.users u ON u.document->>'department' = d.id
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND COALESCE((u.document->>'deleted')::boolean, false) = false
ORDER BY department_name, user_name""",
    ),
    (
        "Show companies with their current deal count and total pipeline value",
        """SELECT c.id,
  c.document->>'companyName' AS company_name,
  COUNT(d.id)::bigint AS open_deal_count,
  COALESCE(SUM((d.document->>'grand_total_in_usd')::numeric), 0) AS pipeline_value_usd
FROM public.companies c
LEFT JOIN public.deals d ON d.document->>'company' = c.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND COALESCE((d.document->>'deleted')::boolean, false) = false
GROUP BY c.id, c.document->>'companyName'
ORDER BY pipeline_value_usd DESC""",
    ),
    (
        "List all companies with department and owner name",
        """SELECT c.id,
  c.document->>'companyName' AS company_name,
  d.document->>'name' AS department_name,
  u.document->>'name' AS owner_name
FROM public.companies c
LEFT JOIN public.departments d ON c.document->>'department' = d.id
LEFT JOIN public.users u ON c.document->>'companyOwner' = u.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
ORDER BY department_name, company_name""",
    ),
    (
        "Show technologies with their category names",
        """SELECT t.id,
  t.document->>'name' AS technology_name,
  c.document->>'name' AS category_name
FROM public.technologies t
LEFT JOIN public.categories c ON t.document->>'category' = c.id
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
ORDER BY category_name, technology_name""",
    ),

    # --- LINKED DATA PATTERNS (critical: these were all failing with LLM hallucinations) ---
    (
        "Get tasks linked to this company Acme",
        """SELECT t.id,
  t.document->>'Task' AS task_title,
  t.document->>'status' AS status,
  t.document->>'priority' AS priority,
  t.document->>'due_date' AS due_date
FROM public.createtasks t
JOIN public.companies c ON t.document->>'company' = c.id
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyName' ILIKE '%Acme%'
ORDER BY t.updated_at DESC""",
    ),
    (
        "Get tasks linked to this deal Deal Name",
        """SELECT t.id,
  t.document->>'Task' AS task_title,
  t.document->>'status' AS status,
  t.document->>'priority' AS priority,
  t.document->>'due_date' AS due_date
FROM public.createtasks t
JOIN public.deals d ON t.document->>'deal' = d.id
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND COALESCE((d.document->>'deleted')::boolean, false) = false
  AND d.document->>'name' ILIKE '%Deal Name%'
ORDER BY t.updated_at DESC""",
    ),
    (
        "Get contacts linked to this company Acme",
        """SELECT ct.id,
  ct.document->>'firstName' AS first_name,
  ct.document->>'lastName' AS last_name,
  ct.document->>'email' AS email,
  ct.document->>'phoneNumber' AS phone,
  ct.document->>'jobTitle' AS job_title
FROM public.contacts ct
JOIN public.companies c ON ct.document->>'company' = c.id
WHERE COALESCE((ct.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyName' ILIKE '%Acme%'
ORDER BY ct.updated_at DESC""",
    ),
    (
        "Get deals linked to this company Acme",
        """SELECT d.id,
  d.document->>'name' AS deal_name,
  d.document->>'stage' AS stage,
  (d.document->>'grand_total_in_usd')::numeric AS value_usd,
  d.document->>'closeDate' AS close_date
FROM public.deals d
JOIN public.companies c ON d.document->>'company' = c.id
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyName' ILIKE '%Acme%'
ORDER BY d.updated_at DESC""",
    ),
    (
        "Get invoices linked to this company Acme",
        """SELECT i.id,
  i.document->>'invoice_number' AS invoice_number,
  i.document->>'payment_status' AS payment_status,
  (i.document->>'grandtotal_in_usd')::numeric AS amount_usd,
  i.document->>'invoice_date' AS invoice_date,
  i.document->>'due_date' AS due_date
FROM public.invoices i
JOIN public.companies c ON i.document->>'company' = c.id
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyName' ILIKE '%Acme%'
ORDER BY i.updated_at DESC""",
    ),
    (
        "Get sales orders linked to this company Acme",
        """SELECT s.id,
  s.document->>'sales_number' AS sales_number,
  s.document->>'status' AS status,
  (s.document->>'grand_total_in_usd')::numeric AS amount_usd,
  s.document->>'sales_date' AS sales_date
FROM public.sales s
JOIN public.companies c ON s.document->>'company' = c.id
WHERE COALESCE((s.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND c.document->>'companyName' ILIKE '%Acme%'
ORDER BY s.updated_at DESC""",
    ),

    # --- DETAIL LOOKUP PATTERNS ---
    (
        "Get details for this deal Project Alpha",
        """SELECT id, document, updated_at
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'name' ILIKE '%Project Alpha%' OR id = 'Project Alpha')
ORDER BY updated_at DESC
LIMIT 25""",
    ),
    (
        "Get details for this invoice INV-001",
        """SELECT id, document, updated_at
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'invoice_number' ILIKE '%INV-001%' OR id = 'INV-001')
ORDER BY updated_at DESC
LIMIT 25""",
    ),

    # --- USER-SCOPED PATTERNS ---
    (
        "Get deals owned by this user John",
        """SELECT d.id,
  d.document->>'name' AS deal_name,
  d.document->>'stage' AS stage,
  (d.document->>'grand_total_in_usd')::numeric AS value_usd
FROM public.deals d
JOIN public.users u ON d.document->>'owner' = u.id
WHERE COALESCE((d.document->>'deleted')::boolean, false) = false
  AND u.document->>'name' ILIKE '%John%'
ORDER BY d.updated_at DESC""",
    ),
    (
        "Get companies owned by this user John",
        """SELECT c.id,
  c.document->>'companyName' AS company_name,
  c.document->>'email' AS email,
  c.document->>'city' AS city
FROM public.companies c
JOIN public.users u ON c.document->>'companyOwner' = u.id
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
  AND u.document->>'name' ILIKE '%John%'
ORDER BY c.updated_at DESC""",
    ),
    (
        "Get all open tasks for this user John",
        """SELECT t.id,
  t.document->>'Task' AS task_title,
  t.document->>'status' AS status,
  t.document->>'priority' AS priority,
  t.document->>'due_date' AS due_date
FROM public.createtasks t
JOIN public.users u ON t.document->>'owner' = u.id
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND LOWER(t.document->>'status') NOT IN ('done', 'completed', 'closed')
  AND u.document->>'name' ILIKE '%John%'
ORDER BY t.document->>'due_date' ASC""",
    ),

    # --- TARGET PATTERNS ---
    (
        "Get target details for this user John",
        """SELECT t.id,
  t.document->>'month' AS month,
  t.document->>'year' AS year,
  t.document->>'target' AS target,
  t.document->>'achieved' AS achieved,
  t.document->>'score' AS score,
  u.document->>'name' AS user_name
FROM public.targets t
JOIN public.users u ON t.document->>'user' = u.id
WHERE u.document->>'name' ILIKE '%John%'
ORDER BY t.document->>'year' DESC, t.document->>'month' DESC""",
    ),
    (
        "Get target vs achieved for all users",
        """SELECT u.document->>'name' AS user_name,
  t.document->>'month' AS month,
  t.document->>'year' AS year,
  t.document->>'target' AS target,
  t.document->>'achieved' AS achieved,
  t.document->>'score' AS score
FROM public.targets t
JOIN public.users u ON t.document->>'user' = u.id
ORDER BY t.document->>'year' DESC, t.document->>'month' DESC, user_name""",
    ),

    # --- OVERDUE / AGING ---
    (
        "Overdue invoice aging and outstanding amount by company",
        """SELECT c.document->>'companyName' AS company_name,
  i.document->>'invoice_number' AS invoice_number,
  (i.document->>'grandtotal_in_usd')::numeric AS amount_usd,
  (i.document->>'remaining_amount')::numeric AS remaining_usd,
  i.document->>'due_date' AS due_date
FROM public.invoices i
JOIN public.companies c ON i.document->>'company' = c.id
WHERE COALESCE((i.document->>'deleted')::boolean, false) = false
  AND COALESCE((c.document->>'deleted')::boolean, false) = false
  AND i.document->>'payment_status' NOT IN ('paid', 'cancelled')
  AND (i.document->>'due_date')::date < CURRENT_DATE
ORDER BY due_date ASC""",
    ),

    # --- CONTACT FILTER PATTERNS ---
    (
        "Get contacts by job title Manager",
        """SELECT id,
  document->>'firstName' AS first_name,
  document->>'lastName' AS last_name,
  document->>'email' AS email,
  document->>'jobTitle' AS job_title
FROM public.contacts
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'jobTitle' ILIKE '%Manager%'
ORDER BY last_name""",
    ),
    (
        "Get companies by region Asia",
        """SELECT id,
  document->>'companyName' AS company_name,
  document->>'region' AS region,
  document->>'city' AS city
FROM public.companies
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'region' ILIKE '%Asia%'
ORDER BY company_name""",
    ),

    # --- LOST DEAL PATTERNS ---
    (
        "Opportunities lost in July",
        """SELECT id,
  document->>'name' AS deal_name,
  document->>'stage' AS stage,
  (document->>'grand_total_in_usd')::numeric AS value_usd,
  document->>'closeDate' AS close_date
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Lost'
  AND EXTRACT(MONTH FROM (document->>'closeDate')::timestamptz) = 7
ORDER BY close_date DESC""",
    ),
    (
        "Lost deals last quarter",
        """SELECT id,
  document->>'name' AS deal_name,
  (document->>'grand_total_in_usd')::numeric AS value_usd,
  document->>'closeDate' AS close_date
FROM public.deals
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'stage' = 'Closed Lost'
  AND (document->>'closeDate')::timestamptz >= date_trunc('quarter', CURRENT_DATE - INTERVAL '3 months')
  AND (document->>'closeDate')::timestamptz < date_trunc('quarter', CURRENT_DATE)
ORDER BY close_date DESC""",
    ),

    # --- FOLLOW-UP / ACTIVITY PATTERNS ---
    (
        "Any follow-ups overdue this week",
        """SELECT id,
  document->>'Task' AS task_title,
  document->>'status' AS status,
  document->>'priority' AS priority,
  document->>'due_date' AS due_date
FROM public.createtasks
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND LOWER(document->>'status') NOT IN ('done', 'completed', 'closed')
  AND (document->>'due_date')::date <= CURRENT_DATE + INTERVAL '7 days'
  AND (document->>'due_date')::date >= CURRENT_DATE - INTERVAL '7 days'
ORDER BY due_date ASC""",
    ),
    (
        "What tasks are pending for the sales team",
        """SELECT t.id,
  t.document->>'Task' AS task_title,
  t.document->>'status' AS status,
  t.document->>'priority' AS priority,
  t.document->>'due_date' AS due_date,
  u.document->>'name' AS owner_name
FROM public.createtasks t
LEFT JOIN public.users u ON t.document->>'owner' = u.id
WHERE COALESCE((t.document->>'deleted')::boolean, false) = false
  AND LOWER(t.document->>'status') = 'pending'
ORDER BY due_date ASC""",
    ),

    # --- HIGH-ACTIVITY COMPANIES ---
    (
        "High activity companies with weak payment conversion",
        """SELECT c.document->>'companyName' AS company_name,
  COUNT(DISTINCT d.id)::bigint AS deal_count,
  COUNT(DISTINCT i.id)::bigint AS invoice_count,
  COALESCE(SUM(CASE WHEN i.document->>'payment_status' = 'paid'
    THEN (i.document->>'grandtotal_in_usd')::numeric ELSE 0 END), 0) AS paid_revenue_usd,
  COALESCE(SUM((i.document->>'grandtotal_in_usd')::numeric), 0) AS total_invoiced_usd
FROM public.companies c
LEFT JOIN public.deals d ON d.document->>'company' = c.id
  AND COALESCE((d.document->>'deleted')::boolean, false) = false
LEFT JOIN public.invoices i ON i.document->>'company' = c.id
  AND COALESCE((i.document->>'deleted')::boolean, false) = false
WHERE COALESCE((c.document->>'deleted')::boolean, false) = false
GROUP BY c.document->>'companyName'
HAVING COUNT(DISTINCT d.id) >= 2
ORDER BY deal_count DESC, paid_revenue_usd ASC
LIMIT 20""",
    ),

    # --- INVOICE STATUS FILTERS ---
    (
        "Get all draft invoices",
        """SELECT id,
  document->>'invoice_number' AS invoice_number,
  document->>'payment_status' AS payment_status,
  (document->>'grandtotal_in_usd')::numeric AS amount_usd,
  document->>'due_date' AS due_date
FROM public.invoices
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'payment_status' = 'draft'
ORDER BY updated_at DESC""",
    ),
    (
        "Get confirmed sales orders",
        """SELECT id,
  document->>'sales_number' AS sales_number,
  document->>'status' AS status,
  (document->>'grand_total_in_usd')::numeric AS amount_usd
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'status' = 'Confirm'
ORDER BY updated_at DESC""",
    ),
    (
        "Get cancelled sales orders",
        """SELECT id,
  document->>'sales_number' AS sales_number,
  document->>'status' AS status,
  (document->>'grand_total_in_usd')::numeric AS amount_usd
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND document->>'status' = 'Cancelled'
ORDER BY updated_at DESC""",
    ),
]