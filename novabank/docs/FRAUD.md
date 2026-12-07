# Fraud detection

Deterministic, rule-based (no LLM, no ML). Same input → same score, always.

## How it works
Every transfer (UI, teller, agent-approved) is scored **inside the transfer's DB transaction** (`TransferListener`).
Points from matching rules are summed (cap 100). Score ≥ 30 → alert (MEDIUM); ≥ 60 → HIGH.
Flagged transfers still complete (flag-and-alert, not block). The customer resolves alerts: "This was me" / "Report fraud" (opens a support ticket).
`POST /api/fraud/rescan` re-scores history; results equal inline detection (tested) and are idempotent.

## Rules (defaults in `domain/fraud.py::FraudThresholds`)
| Rule | Trigger | Pts |
|---|---|---|
| large_amount | ≥ $5,000 / ≥ $10,000 | 25 / 40 |
| amount_vs_baseline | ≥ 4× 30-day average (≥3 prior, ≥ $500) | 25 |
| new_payee_large_amount | first payment to payee, ≥ $1,000 | 25 |
| balance_drain | ≥ 80% of balance, ≥ $1,000 | 25 |
| velocity | ≥ 4 transfers in 10 min | 30 |
| daily_outbound | ≥ $15,000 in 24h | 25 |
| structuring | $9,000–$9,999.99, or split totals ≥ $10k | 35 |
| duplicate_payment | same payee + amount recently | 20 |
| rapid_pass_through | money received then sent on (loan proceeds excluded) | 25 |
| new_account | account < 7 days old, ≥ $1,000 | 20 |
| off_hours | 00:00–05:00 local (America/New_York) | 10 |
| round_amount | ≥ $2,000, multiple of $500 | 5 |

## Tuning
Override `Settings.fraud = FraudThresholds(...)`. Add a rule by implementing `FraudRule` and appending to `DEFAULT_RULES`.

## Agent
Read-only tool `list_fraud_alerts`. The agent cannot confirm, dismiss or report alerts (architecture test + evals enforce it).

## Not covered
Device/IP/geo signals, payee-account age, sanctions/watchlists, ML scoring, transfer blocking/step-up auth.
