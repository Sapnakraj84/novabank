# Deploying to Vercel

Design: two Vercel projects (`novabank-web`, `novabank-api`) + Neon (Postgres), Upstash (Redis), private Blob, and a scan container.
This file covers what the code now supports and the deploy steps. Security gaps that remain are listed at the end.

## Code blockers: status
| Blocker | Fix |
|---|---|
| Anyone could create money at registration | Opening balance is always $0 (`max_opening_deposit_cents=0`); production refuses to start if it is raised |
| Seeded demo users + teller with a shared password | `seed_demo` is off in production (`NOVABANK_ENV=production`) |
| SQLite | Postgres backend (`DATABASE_URL`); row locks (`SELECT … FOR UPDATE`), accounts locked in ascending id order |
| Chat memory in process | LangGraph `PostgresSaver` when `DATABASE_URL` is set |
| Login throttle in process | `RedisLoginThrottle` when `REDIS_URL` is set (keys are hashed) |
| Uploads on local disk | Private bucket, random names, never overwritten, no public URLs: `SupabaseFileStore` when `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` are set, else `BlobFileStore` when `BLOB_READ_WRITE_TOKEN` is set |
| 5 MB upload cap | 4 MB (Vercel body limit is 4.5 MB) |
| Signing key written to disk | Production requires `NOVABANK_SECRET` (≥ 32 chars); never generated |
| `temperature=0` rejected by the model | Removed |
| Raw TCP ClamAV | `HttpScanRule` → `scan_service/` over HTTPS, fail-closed |
| Signature records gateway IP | Reads `x-vercel-forwarded-for` / `x-forwarded-for` when `TRUST_PROXY_HEADERS=1` (default in production) |
| Old `backend/app` folder | Excluded from the function bundle (`vercel.json`); delete the folder from your checkout |

`Settings.validate()` makes the app refuse to start in production with any of these missing.

## Environment variables
**API project (root `backend`):** `NOVABANK_ENV=production`, `NOVABANK_SECRET`, `DATABASE_URL`, `REDIS_URL`, a file store (`SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` + optional `SUPABASE_BUCKET`, or `BLOB_READ_WRITE_TOKEN`), `SCANNER_URL`, `SCANNER_TOKEN`, `ORIGIN_SECRET`, `ANTHROPIC_API_KEY`, `LLM_MODEL`.
**Web project (root `frontend`):** `API_ORIGIN` (e.g. `https://api.<domain>`), `ORIGIN_SECRET` (same value as the API).
Mark all as sensitive. Use a different `ANTHROPIC_API_KEY` and database branch for previews.

## Steps
1. Push to Git (keep `.env` out). Run `make test lint evals` locally; `make test-pg` against a Postgres.
2. Provision the database (Supabase or Neon), Upstash Redis, and a **private** file bucket (Supabase Storage bucket `uploads`, or Vercel Blob).
   Supabase: use the *Transaction pooler* string (port 6543) as `DATABASE_URL` for the app, and the direct/session string when running `novabank.migrate`. The service-role key is server-only; never put it in the web project. Deploy `scan_service/` (see its README).
3. Create `novabank-api` (root `backend`) and set the variables above.
4. Migrate from CI or your laptop, not at app start: `DATABASE_URL=… python -m novabank.migrate` (idempotent; also creates chat-memory tables).
5. Create a teller/staff account through a controlled process (production has no seeded users); customers are funded by the bank, not by registration.
6. Create `novabank-web` (root `frontend`). `frontend/vercel.ts` rewrites `/api/*` to the API and adds `x-origin-secret`.
7. Add domains, then Vercel Firewall rules (log first, then enforce).
8. Smoke test: log in, transfer with approval, sign a loan, upload a clean file and the EICAR test file, chat. Confirm `curl https://api.<domain>/api/login` **without** the secret returns 403.

## Verify on the first preview deploy (not testable here)
- `frontend/vercel.ts`: the `routes` + `transforms` syntax follows Vercel's changelog example. If the build rejects it, set the header with the syntax the current docs show; the API-side check is what matters.
- Which client IP the API sees behind the rewrite (affects the signature IP record and any IP rules).
- Cold-start time with the LangChain dependencies; slow agent replies through the rewrite.
- `SupabaseFileStore` / `BlobFileStore` against the real stores (unit-tested with fakes); chat memory on Supabase's transaction pooler (if it errors, use the session pooler string for that).
- The scan container itself (client side is tested).

## Still open (see the design doc's phases)
Multi-factor sign-in, Secure/HttpOnly cookie sessions + CSRF, CSP, per-customer chat quotas in Redis, a least-privilege database role,
audit-log export, backups with a tested restore, concurrent-load testing at your expected scale. Do not hold real money or customer data until these are done.
