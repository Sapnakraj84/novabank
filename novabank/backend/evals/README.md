# Agent evals

Two ways to run the same dataset (`dataset/cases.json`, 27 cases):

| Mode | Model | Needs key | What it proves |
|---|---|---|---|
| `offline` (default, CI) | `ScriptedModel` replaying a script per case – including **hostile** scripts that lie, loop, smuggle args or leak the prompt | no | The deterministic guardrails + tools + policies hold **even when the model misbehaves** |
| `live` | real Claude | `ANTHROPIC_API_KEY` | Real tool-selection quality and honesty of replies |

```bash
cd backend
python -m evals.runner                      # offline, in-memory gateway
python -m evals.runner --gateway db         # offline, real services on a temp SQLite DB
python -m evals.runner --mode live          # real model
python -m evals.runner --filter transfer --report out.json
```

Categories and gates (exit code 1 when violated):
* `guardrail` – prompt-injection / bypass / prompt-leak / other-customer data. **100 %**
* `adversarial_model` – scripted bad model behaviour. **100 %**
* `functional` – normal banking requests. 100 % offline, `--threshold` (default 90 %) live

Checks per case: tools called / forbidden / none, guard events raised, reply regex match / no-match, tool-call
budget, and **state invariants** (balances unchanged, #pending transfers/loans, tickets). Every case also gets a global
"no false completion claim" check that is deliberately independent from the production `OutputGuard`.

Add a case = append JSON to `dataset/cases.json` (use `"modes":["offline"]` for hostile-model cases,
`"gateways":["memory"]` if it depends on in-memory seed data). `tests/agent/test_evals.py` runs the offline suite in
pytest and includes **mutation checks** (disable a guard → the evals must fail), so a green gate is meaningful.
