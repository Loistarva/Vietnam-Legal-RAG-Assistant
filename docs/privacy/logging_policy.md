# Logging privacy policy

Production logs record operational metadata rather than conversation content. Use the canonical LogEvent, the metadata allow-list and `StructuredLogger`; route all event destinations through the sanitized sink.

## Data handling

- Do not persist raw query/prompt, model draft/answer, evidence text, request/response body, headers, cookies or environment mappings in production logs.
- Drop Authorization, API-key, password, token and secret-bearing keys recursively. Preserve numeric token usage metrics only under their documented metric keys.
- Redact email, Vietnamese-style phone patterns, standalone 9/12-digit ID patterns, Bearer credentials, common token prefixes and secret assignments in string values. Redact configured secret values wherever they occur, including otherwise permitted metadata fields.
- Dev 5 supplies the actual configured API keys/other runtime secrets through `PIIMasker(secret_values=...)`. Do not dump environment variables to discover secrets, or include real secrets in examples/tests.
- Debug mode requires explicit `PIIMasker(debug=True)`. It may retain query/prompt/draft fields but applies the same masking. Keep it disabled for production and official evaluation unless an approved privacy procedure says otherwise.

The masker is deterministic pattern handling, not a general detector of names, addresses, every international phone format or arbitrary unconfigured credentials. Unknown sensitive values can escape pattern detection; omit raw text and pass actual secret values to the masker. A log cannot establish that source content is legally correct or that an answer is semantically grounded.

Known false positives include non-sensitive standalone numeric references that match a phone or identity-number pattern. Known misses include names and addresses in free text, phone numbers outside the recognized formats, and credentials supplied in unfamiliar formats without a configured secret value. Keep free-text fields out of production metadata.

## Storage and incidents

Use a restricted local destination, one process per path. Keep real runtime logs outside Git; `logs/` remains ignored. The only versioned exception is the explicitly staged synthetic `logs/sample_request.jsonl`, generated from fake metadata and checked against the canonical schema.

The deployment owner sets access control, retention and rotation before enabling persistent logging. Do not interpret this module as approving production PII persistence. Health diagnostics carry fixed codes and counters, never raw exception text, event payload, destination path or credentials. Review queue drops/write failures using `stats`; logging failure must not change the user-facing answer.

## Session storage and retention (FR7.2, FR7.4, NFR7.1)

- When Session Manager is enabled (`configs/sessions.yaml`), production logs record only the HMAC digest `session_hash` (`sh_<16 hex>` keyed by `LEGAL_RAG_SESSION_HASH_KEY`, >= 32 characters in live mode) and never the raw `session_id` (`FR7.1-AC3`).
- Session history is stored outside Git in SQLite (`LEGAL_RAG_SESSION_DB`, default `data/runtime/sessions.sqlite3`, ignored via `.gitignore`) with `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`.
- User input and generated/policy messages (`question`, `effective_query`, `answer`, `clarification`, `abstention_message`, `error.message`) are PII-masked before writing (`[REDACTED_EMAIL]`, `[REDACTED_PHONE]`, `[REDACTED_ID]`); public legal evidence excerpts (`evidence.content`) are kept verbatim.
- Sessions expire after `session_ttl_days` (default 30 days) and can be hard-deleted immediately via `POST /api/v1/sessions/delete` (`ON DELETE CASCADE`). Expired sessions are purged on API startup and both expired sessions and JSONL log files older than `log_retention_days` (default 30 days) are purged via `python scripts/purge_expired.py`.
- Enabling persistent session storage for real end users requires legal/privacy review sign-off (`NFR7.3`).
