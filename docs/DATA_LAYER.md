# Data layer: design notes

## Why two databases
**PostgreSQL** holds identity (`users`, `refresh_tokens`): rows that need unique constraints, foreign keys with cascade, and transactional rotation.
**MongoDB** holds documents whose shape tracks the analysis response, which has already changed several times: `reports`, `analysis_cache`, `share_links`, `zoning_audit`. They are read whole, never joined to users in SQL (`user_id` is a plain string), and several expire on their own via TTL indexes.

This is a deliberate split, not polyglot for its own sake. A report could live in Postgres as JSONB; the Mongo choice is justified mainly by TTL expiry, aggregation over nested documents, and schema evolution without migrations. If operating two databases were too costly, collapsing to Postgres + JSONB would be a defensible move.

## Auth decisions
| Decision | Reason |
|---|---|
| Argon2id | Memory-hard; current OWASP recommendation. Rehash-on-login when parameters change. |
| Short JWT (15 min) + opaque refresh token | Access checks need no database hit; revocation happens at refresh time. |
| Refresh tokens hashed (SHA-256), single-use, rotated | A database leak doesn't leak sessions. Replay of a used token revokes the whole family. |
| `SELECT ... FOR UPDATE` on rotation | Serializes concurrent refreshes of the same token. |
| Algorithm pinned to HS256, issuer + required claims enforced | Blocks `alg=none` and token confusion. Tested. |
| Equal-work login for unknown emails; identical 401 body | No account enumeration by timing or message. |
| Role in the token | No DB read per request. Cost: a role change or deactivation applies when the token expires (<= 15 min). |

## MongoDB decisions
- **Idempotent saves:** unique `(user_id, fingerprint)` + `$setOnInsert` upsert, so retries and cache hits never duplicate a report.
- **Keyset pagination on `_id`** (time-ordered ObjectId): constant cost for deep pages, unlike `skip`.
- **Cache key = hash(normalized inputs + scoring-profile hash)**: editing scoring weights invalidates stale scores automatically.
- **What is cached:** only complete live results (POIs and census present). Degraded or mock results are not, and a result without the AI narrative gets a 15-minute TTL instead of 6 hours.
- **Share links** are capability URLs: 256-bit random token, stored as a hash, TTL index, revocable, one live link per report.
- **Validator** (`$jsonSchema`, `validationAction: error`) on `reports`: malformed documents are rejected by the database, not only by app code.
- **Audit log** is append-only by construction (the app has no update or delete path for it).

## Failure behavior
Persistence is best-effort around the core product. Cache, save, and audit calls go through one guard: on a connection failure it logs, opens a 30-second circuit breaker, and returns a default, so `/analyze-site` still answers. History endpoints return an honest `503` rather than an empty list. Non-connection errors (bugs, bad documents) are logged with a stack trace and do **not** open the breaker. Verified by stopping MongoDB while serving a signed-in analysis.

## Known limits (next steps)
- **Refresh token storage:** it lives in `localStorage`, which XSS can read. The stronger setup is an httpOnly SameSite cookie, which needs the API and SPA on one site.
- **Rate limiter is in-process.** Horizontal scale needs the same interface backed by Redis.
- **Role changes** take up to one access-token lifetime to apply.
- **Location grouping** uses a ~110 m grid, so two points straddling a cell edge won't share a history. One address always geocodes to one point, so this only affects nearby-but-different addresses.
- **No email verification or password reset yet.**
- **Strict rotation across tabs:** the client serializes refreshes with `navigator.locks`; without it two tabs refreshing together would look like token theft.
