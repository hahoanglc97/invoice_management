# Hosted vision extraction first, local extraction later

Local Tesseract reads printed invoices but produced no usable draft values, and it cannot read handwritten Vietnamese invoices. The owner decided (2026-12-10) to make extraction by sending invoice originals to the DeepSeek vision API the primary path. This reverses the earlier text-only privacy default (owner decision B6 in the old design docs, see git history at `db26c50`). A local, offline extraction path (Tesseract plus rule-based parsing) is deferred until the hosted path works well, and stays as a planned fallback rather than being removed.

## Consequences

- Invoice originals leave the machine for every hosted extraction.
- DeepSeek exposes an OpenAI-compatible Chat Completions API, not the OpenAI Responses API the first adapter used, so the provider adapter is rewritten and its output is validated locally.
- Without network access or an API key, invoices are entered manually until the local extraction path exists.
