### Get details for this company: Acme
- **Status**: 🟩 SUCCESS
- **Time**: 0.06s
```sql
SELECT id, document, updated_at FROM public.companies WHERE COALESCE((document->>'deleted')::boolean, false) = false AND document->>'companyName' ILIKE '%Acme%' ORDER BY updated_at DESC LIMIT 25
```
**Answer:**
- **Intent:** Get details for this company: Acme
- **Result Count:** 0
- **Summary:** Query returned no rows.
- **SQL Used:** `SELECT id, document, updated_at FROM public.companies WHERE COALESCE((document->>'deleted')::boolean, false) = false AND document->>'companyName' ILIKE '%Acme%' ORDER BY updated_at DESC LIMIT 25`

### Get details for this contact: John
- **Status**: 🟥 ERROR
- **Time**: 34.99s
- **Error**: no_data_found
- **Detail**: None

### Get details for this deal: 123
- **Status**: 🟥 ERROR
- **Time**: 56.30s
- **Error**: no_data_found
- **Detail**: None

### Get details for this invoice: 123
- **Status**: 🟥 ERROR
- **Time**: 56.67s
- **Error**: no_data_found
- **Detail**: None

### Get details for this sales order: 123
- **Status**: 🟩 SUCCESS
- **Time**: 128.10s
```sql
SELECT id, document
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'sales_number') = 'SO00001'
```
**Answer:**
- **Intent:** Get details for this sales order: 123
- **Result Count:** 1
- **Summary:** Found 1 matching row. id=688c974a3047a3e148eaec31, document={'__v': 0, '_id': '688c974a3047a3e148eaec31', 'tax': 18, 'items': [{'_id': '688c974a3047a3e148eaec32', 'product': '680b4c634d43ed4fa5ce9042', 'discount': 0, 'quantity': 9, 'unit_price': 1, 'total_price': 9, 'product_name': 'Design - UI/UX Support Package - 80 Hours', 'project_type': '67fccb5785eab82b7f919697', 'discount_type': 'percentage', 'total_price_in_usd': 0.94}, {'_id': '688c974a3047a3e148eaec33', 'product': '680b4cde7ebf3acd5b169a92', 'discount': 0, 'quantity': 3, 'unit_price': 22, 'total_price': 66, 'product_name': 'PHP Fixed Cost Project', 'project_type': '680b32992177b35dc577262e', 'discount_type': 'percentage', 'total_price_in_usd': 6.86}], 'status': 'Cancelled', 'company': '688c551ccd8bbb5c117fc8bb', 'deleted': False, 'currency': 'NOK', 'subtotal': 75, 'tax_name': 'GST', 'createdAt': '2025-06-26T17:15:11.995Z', 'deletedAt': None, 'updatedAt': '2025-08-18T10:51:56.280Z', 'activities': 'Website development and deployment', 'salesOwner': '683fd7aedcbb6d28891ae370', 'sales_date': '2025-06-26T17:15:11.995Z', 'tax_amount': 13.5, 'grand_total': 88.5, 'isRecurring': False, 'recurringDay': '', 'sales_number': 'SO00001', 'odoo_sales_id': '', 'discount_amount': 0, 'subtotal_in_usd': 7.79, 'grand_total_in_usd': 9.2, 'isLineupMailSended': True, 'sales_updated_date': '2026-03-10T09:25:16.605Z', 'lineupEmailComments': '', 'createdByCompanyOwner': '683fd734dcbb6d28891ae2f6', 'discount_amount_in_usd': 0}
- **SQL Used:** `SELECT id, document
FROM public.sales
WHERE COALESCE((document->>'deleted')::boolean, false) = false
  AND (document->>'sales_number') = 'SO00001'`

### Get tasks linked to this company: Acme
- **Status**: 🟥 ERROR
- **Time**: 35.84s
- **Error**: invalid_sql
- **Detail**: Unknown top-level column 'company_id' on table 'tasks'. Use document->>'fieldName' for JSONB business fields.

### Get tasks linked to this deal: 123
- **Status**: 🟥 ERROR
- **Time**: 60.97s
- **Error**: invalid_sql
- **Detail**: Unknown top-level column 'deal_id' on table 'tasks'. Use document->>'fieldName' for JSONB business fields.

### Get contacts linked to this company: Acme
- **Status**: 🟥 ERROR
- **Time**: 62.28s
- **Error**: invalid_sql
- **Detail**: Unknown top-level column 'name' on table 'companies'. Use document->>'fieldName' for JSONB business fields.

### Get deals linked to this company: Acme
- **Status**: 🟥 ERROR
- **Time**: 52.45s
- **Error**: invalid_sql
- **Detail**: Unknown top-level column 'companyId' on table 'deals'. Use document->>'fieldName' for JSONB business fields.

### Get invoices linked to this company: Acme
- **Status**: 🟥 ERROR
- **Time**: 115.57s
- **Error**: invalid_sql
- **Detail**: Unknown top-level column 'company_id' on table 'invoices'. Use document->>'fieldName' for JSONB business fields.

