# NovaBank backend

FastAPI + LangChain (Python ≥ 3.11).

## Setup
```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt                         # runtime only
pip install -r requirements-dev.txt                     # + pytest, ruff, mypy, coverage
```

## Run
```bash
export ANTHROPIC_API_KEY=sk-ant-...      # optional: only the /api/chat assistant needs it
uvicorn novabank.main:app --reload --port 8000
```
* Interactive API docs: http://127.0.0.1:8000/docs · health: `/healthz`
* First start creates `data/novabank.db` and seeds 10 customers (1001-1010) + teller. Delete `data/` to reset.
* Env vars: `ANTHROPIC_API_KEY`, `LLM_MODEL`, `NOVABANK_DB`, `NOVABANK_UPLOADS`, `NOVABANK_SECRET`, `CLAMD_HOST/PORT`.

## Layout
```
novabank/
  config.py            frozen Settings (all business rules + limits)
  errors.py            DomainError hierarchy → HTTP status/code
  domain/              pure rules: money, policies, approval state machine, contract, models (no I/O)
  infra/               SQLite schema + Unit of Work, repositories, password hasher, signer, clock
  services/            use-cases: auth, accounts, transfers, approvals, loans, documents, issues, audit
                       container.py = composition root (the only place that wires concrete classes)
  uploads/             scanner pipeline + file store
  agent/               ports.py (agent's only view of the bank) · tools.py · guardrails.py · runtime.py
                       gateway.py (adapter to services) · memory_gateway.py · testing.py (fake models) · cli.py
  api/                 app factory, deps (auth), schemas, routers/
  main.py              ASGI entry point
evals/                 dataset/cases.json · runner.py · scorers.py
tests/                 unit · integration · agent · architecture
```

## Tests, lint, types
```bash
pytest                         # 136 tests, no network, no API key
pytest --cov=novabank          # coverage
pytest tests/agent             # agent only (in-memory gateway, scripted model)
pytest tests/architecture      # layering + "agent cannot move money" fitness tests
ruff check . && ruff format --check . && mypy
```

## Agent in isolation
```bash
python -m novabank.agent.cli --offline --trace          # no key, no DB
python -m novabank.agent.cli --live --trace             # real model
python -m evals.runner                                   # offline evals (guardrails vs hostile model)
python -m evals.runner --mode live                       # real-model evals
```
See `evals/README.md`.

## Extending
* New transfer rule → add a `TransferRule` class in `domain/policies.py`, register it in `TransferPolicy.default`.
* New upload rule → add a `ScanRule` in `uploads/scanner.py` and append to `UploadScanner.default`.
* New agent capability → add a **read or propose** method to `agent/ports.py`, implement in `gateway.py` **and**
  `memory_gateway.py`, add a strict-schema tool in `agent/tools.py`, add evals. Never add an executing method (the
  architecture tests will fail).
* Swap SQLite → implement the repositories against another DB; services are unchanged.
