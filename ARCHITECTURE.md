# Architecture

Telegram (private chat only) → validated single incident → SQLite WAL → human moderation in protected FastAPI API / web console.

- Supported inputs: an enumerated incident category and a bare ASCII domain. No arbitrary payloads, phone numbers, card data, full URLs, attachments, external calls or bulk check.
- Telegram actor is pseudonymized by keyed HMAC. There is no public lookup of reports; moderation status is not a fraud verdict.
- Duplicate reports are identified by actor/category/domain. SQLite BEGIN IMMEDIATE protects duplicate/rate limit/change transactions. A per-actor cap limits new reports to 10/day.
- Single administrator bearer secret; explicit reason and audit record for each status transition. No browser storage of the token. The administration API is loopback-only by Docker config.
- SQLite and native HTML/CSS/JS are intentionally chosen for an isolated small pilot instead of a distributed paid-check architecture. Database and audit retention deletion is explicit via purge command.
- No pluggable external checking or CAPTCHA system is defined. Legitimate future source integration for this independent incident inbox would need its own reviewed requirements, consent and data contract.

Not production certified: see FINAL_REPORT.md.
