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
LEFT JOIN public.users u ON t.document->>'createdBy' = u.id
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
]
