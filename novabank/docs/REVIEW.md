# Architecture & code review (v1 → v2)

Reviewer stance: senior engineer reviewing the first version of this repo against common industry practice
(layered/hexagonal architecture, SOLID, 12-factor config, testability, secure-by-design for an LLM agent).

## Verdict on v1
Functionally correct and well tested, but **not maintainable**: one 400-line `bank.py` mixed HTTP-free business
logic, SQL, sessions, uploads and tickets; the agent imported that module directly; guardrails were ad-hoc; there
was no way to run or evaluate the agent on its own. v2 fixes the structure without changing behaviour.

## Findings and what changed

| # | Finding (v1) | Why it matters | v2 change | Pattern |
|---|---|---|---|---|
| 1 | `bank.py` god module (accounts, transfers, loans, uploads, sessions, issues, SQL) | Low cohesion, hard to test/change, merge conflicts | Split into `domain/` (pure rules), `infra/` (SQL), `services/` (use-cases), `api/` (HTTP), `agent/` | Layered / hexagonal architecture |
| 2 | SQL scattered through business logic | Can't swap DB, can't unit-test rules | One repository per aggregate; services never write SQL | Repository |
| 3 | Manual `BEGIN/COMMIT` in each function | Easy to forget rollback; inconsistent isolation | `UnitOfWork` context manager owns the transaction and exposes repositories | Unit of Work |
| 4 | Transfer rules were inline `if` statements, duplicated for teller / agent / approval | Rules drift; agent could differ from UI | `TransferPolicy` = ordered list of `TransferRule` objects used by **every** path (UI, teller, agent proposal, approval) | Specification / Chain of Responsibility |
| 5 | Loan rule + amortisation mixed with persistence | Rule change touches DB code | `LoanEligibilityPolicy`, `LoanTerms`, `build_contract` in `domain/` | Policy objects, value objects |
| 6 | Approval status as free strings | Illegal transitions possible | `ActionStatus` enum + `ensure_transition` state machine | State machine |
| 7 | Module-level constants + `monkeypatch(config)` in tests; `time.time()` everywhere | Global state, flaky time tests | Frozen `Settings` dataclass injected at the composition root; `Clock` port with `FixedClock` | Dependency Injection |
| 8 | Concrete classes constructed all over | Tight coupling | `services/container.py` is the **only** wiring point | Composition root |
| 9 | One `BankError` for everything; tests asserted `400` for 404/409/422 cases | Clients can't distinguish errors | `DomainError` hierarchy with `code` + HTTP status, translated once in the API layer | Exception hierarchy |
| 10 | Agent tools called `bank.*` directly (the whole banking module was reachable) | Guarantee "agent can't move money" relied on discipline | Agent depends on a **narrow port** (`AgentGateway`) that has no executing method. `ServicesGateway` adapts it. Architecture tests fail the build if that changes | Ports & Adapters, least privilege |
| 11 | Tool schemas inferred from signatures; model could pass extra/odd args | Smuggled params, absurd values | Strict pydantic `args_schema` (`extra="forbid"`, bounded ranges) | Input validation at the boundary |
| 12 | Guardrails were: "tools don't execute" + prompt text | No protection if the model lies or is jailbroken in conversation | `InputGuard`, per-turn `TurnContext` (server-side identity, tool budget), `OutputGuard` (false completion claims, prompt-leak canary), audit trail | Defence in depth |
| 13 | Scanner was one 150-line function | Hard to extend/test rules | `UploadScanner` pipeline of `ScanRule`s + per-format `FormatValidator`s; optional ClamAV rule (fail-closed) | Chain of Responsibility + Strategy |
| 14 | Agent only testable through the whole stack | Slow, needs DB/HTTP/LLM | `InMemoryGateway`, `ScriptedModel`, `KeywordModel`, standalone **CLI**, **eval harness** | Test doubles / hexagonal |
| 15 | No evals | No evidence guardrails hold | 27 eval cases incl. hostile-model cases; hard gate = 100 % on guardrail + adversarial; meta-tests prove the gate can fail (mutation check) | Eval-driven development |
| 16 | No architecture tests | Layering rots silently | AST-based fitness tests (`tests/architecture`) | Architecture fitness functions |
| 17 | No linting / typing / CI | Style & type drift | ruff + mypy (strict on domain/services/infra) + GitHub Actions workflow | — |
| 18 | Frontend: two big files | Hard to navigate | `api/`, `components/`, `features/{auth,banking,assistant}`; single API client with error normalisation; vitest tests | Feature folders |

### Bugs / gaps the new tests and evals caught during the refactor
* Architecture test caught a router importing `infra` → moved session-key hashing behind `AuthService`.
* Evals caught that the output guard let "your loan has been **approved** and credited" through, because the
  "honest wording" allow-list matched the substring `approve` in `approved`. Allow-list tightened.
* Unit test caught that `$50 has been sent…` was not detected (`\b` before `$`). Fixed.
* Test caught a shared message object being re-used in a scripted tool-call loop (duplicate ids) – test bug, fixed.

## Remaining risks / honest limitations
* **Output/input guards are regex heuristics.** They keep the conversation honest but are not the security
  boundary. The boundary is structural: no executing capability for the agent, human approval endpoint, signed
  contract endpoint, policy checks. Do not rely on regexes for safety.
* **Upload scanner is rule-based**, not an AV engine. Add ClamAV (`CLAMD_HOST`) or a commercial scanner in production.
* **Live-model behaviour is unmeasured here.** Offline evals prove the guardrails hold even for a misbehaving
  model; `--mode live` evals (needs `ANTHROPIC_API_KEY`) measure real tool-selection quality and must be run by you.
* Demo-grade infra: SQLite, in-memory chat memory (`InMemorySaver`), in-memory login throttle, token in
  `sessionStorage`, no HTTPS/CSRF/CSP hardening, no rate limit on `/api/chat` (cost control), no real payment rails.
* "Digital signature" = authenticated simple electronic signature (re-entered password + typed legal name + consent,
  bound to the contract hash with an HMAC, stored with timestamp/IP). It is **not** a qualified/PKI signature.
* Money uses integer cents; interest/amortisation is illustrative, not regulatory-grade.


## Addendum: fraud detection
Implemented as a pure domain engine (Specification/Chain of Responsibility), hooked via an Observer inside the transfer transaction so a transfer and its alert commit atomically. Agent gets a read-only tool only.
