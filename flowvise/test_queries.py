import requests
import urllib.parse
import time
import json

queries = [
    "Get details for this company: Acme",
    "Get details for this contact: John",
    "Get details for this deal: 123",
    "Get details for this invoice: 123",
    "Get details for this sales order: 123",
    "Get tasks linked to this company: Acme",
    "Get tasks linked to this deal: 123",
    "Get contacts linked to this company: Acme",
    "Get deals linked to this company: Acme",
    "Get invoices linked to this company: Acme"
]

results = []
for i, q in enumerate(queries):
    print(f"Running query {i+1}/10: {q}")
    start = time.time()
    try:
        url = "http://127.0.0.1:8000/chat?q=" + urllib.parse.quote(q) + "&retries=1&allow_llm_to_see_data=true"
        resp = requests.get(url, timeout=300)
        data = resp.json()
        duration = time.time() - start
        if data.get("error"):
            results.append({"query": q, "status": "ERROR", "error": data["error"], "time": duration, "detail": data.get("detail", "")})
        else:
            results.append({"query": q, "status": "SUCCESS", "sql": data.get("sql"), "answer": data.get("answer"), "time": duration})
    except Exception as e:
        results.append({"query": q, "status": "FAILED", "error": str(e), "time": time.time() - start})

with open("query_results.md", "w", encoding="utf-8") as f:
    for r in results:
        f.write(f"### {r['query']}\n")
        f.write(f"- **Status**: {'🟩 SUCCESS' if r['status'] == 'SUCCESS' else '🟥 ERROR'}\n")
        f.write(f"- **Time**: {r['time']:.2f}s\n")
        if r['status'] == 'SUCCESS':
            f.write(f"```sql\n{r.get('sql', 'N/A')}\n```\n")
            f.write(f"**Answer:**\n{r.get('answer', 'N/A')}\n")
        else:
            f.write(f"- **Error**: {r.get('error', 'N/A')}\n")
            if "detail" in r:
                f.write(f"- **Detail**: {r.get('detail', 'N/A')}\n")
        f.write("\n")
