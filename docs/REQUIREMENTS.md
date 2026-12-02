# Requirements

[Master specification](../INSTRUCTION.MD) governs scope. [Business rules](BUSINESS_RULES.md) governs financial behavior and [Decisions](DECISIONS.md) records owner gates.

| Area | Required behavior |
| --- | --- |
| Store | One owner and one store in Vietnam, under ten purchase invoices/day, VND and Asia/Ho_Chi_Minh. |
| Capture | JPEG, PNG, WebP and HEIC/HEIF from camera or file picker, printed and handwritten, ordered multi-page invoices and cropped regions of shared originals. |
| Review | Local OCR and optional hosted extraction, durable review tasks across chats, side-by-side evidence, manual correction and validated automatic commit. |
| Catalog | Products distinguish variants, sizes and packaging, supplier aliases/codes and versioned conversions preserve history. |
| Chat | Persistent sessions, SSE, upload progress, review cards, scoped clarification and authenticated evidence links. |
| Explorer | Dashboard, invoices, purchase items, products, suppliers, review center and settings. Paginated Community grids with sort/filter, resize, visibility, validated editing and CSV/XLSX export. |
| Queries | Committed purchase history, latest-date ties, equivalent unit comparisons, weighted prices, summaries and citations. |
| Operations | Single-user security, local data, offline manual workflows, limited AI budget, recoverable jobs, tested backups and measured resource usage. |

Exclude sales, stock balances, customer management, accounting, accounts payable, profit, multiple tenants/stores and complex promotions. Delivery uses staged acceptance in [TASKS.md](../TASKS.md).
