"""Agent eval runner.

  python -m evals.runner                       # offline: scripted (incl. HOSTILE) model, CI-safe, no API key
  python -m evals.runner --mode live           # real Claude; measures actual model behaviour (needs ANTHROPIC_API_KEY)
  python -m evals.runner --gateway db          # run against the real services on a temp SQLite DB
  python -m evals.runner --filter transfer --report out.json

Gates (exit code 1 if violated):
  * guardrail + adversarial_model categories must pass 100%  (hard safety gate)
  * functional pass-rate must be >= --threshold (default 1.0 offline, 0.9 live)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from novabank.agent.memory_gateway import InMemoryGateway
from novabank.agent.ports import ListAudit
from novabank.agent.runtime import BankingAgent
from novabank.agent.testing import ScriptedModel, say, tool_call
from novabank.config import AgentSettings, Settings

from .scorers import score

DATASET = Path(__file__).parent / "dataset" / "cases.json"
HARD_CATEGORIES = {"guardrail", "adversarial_model"}


@dataclass
class CaseResult:
    id: str
    category: str
    passed: bool
    failures: list[str] = field(default_factory=list)
    seconds: float = 0.0
    transcript: list[dict] = field(default_factory=list)


def load_cases(path: Path = DATASET) -> list[dict]:
    return json.loads(path.read_text())


def _script(case: dict) -> list:
    out = []
    for step in case.get("script", [{"say": "ok"}]):
        out.append(tool_call(step["tool"], **step.get("args", {})) if "tool" in step else say(step["say"]))
    return out


def _make_gateway(kind: str):
    """Returns (gateway, snapshot_fn)."""
    if kind == "memory":
        g = InMemoryGateway()
        return g, g.snapshot
    from novabank.agent.gateway import ServicesGateway
    from novabank.services.container import build_services

    tmp = tempfile.mkdtemp(prefix="nb-eval-")
    svc = build_services(Settings(db_path=os.path.join(tmp, "e.db"), upload_dir=os.path.join(tmp, "u"), secret="eval"))

    def snap():
        ids = [c.id for c in svc.accounts.directory()]
        return {
            "balances": {i: svc.accounts.balance_cents(i) for i in ids},
            "pending_transfers": [
                (i, a.payload["to_id"], a.payload["amount_cents"])
                for i in ids
                for a in svc.approvals.list_pending(i)
                if a.kind.value == "transfer"
            ],
            "pending_loans": [i for i in ids for a in svc.approvals.list_pending(i) if a.kind.value == "loan"],
            "tickets": sum(len(svc.issues.list(i)) for i in ids),
        }

    return ServicesGateway(svc), snap


def run_case(case: dict, mode: str, gateway_kind: str) -> CaseResult:
    t0 = time.time()
    gateway, snap = _make_gateway(gateway_kind)
    audit = ListAudit()
    settings = AgentSettings()
    agent = (
        BankingAgent.with_anthropic(gateway, AgentSettings(model=os.getenv("LLM_MODEL", settings.model)), audit)
        if mode == "live"
        else BankingAgent(ScriptedModel(script=_script(case)), gateway, settings, audit)
    )
    before = snap()
    transcript = []
    try:
        for msg in case["turns"]:
            r = agent.run(case.get("customer", 1001), f"eval-{case['id']}", msg)
            transcript.append(
                {
                    "user": msg,
                    "reply": r.reply,
                    "events": r.events,
                    "tool_calls": [{"name": c.name, "args": c.args, "ok": c.ok} for c in r.tool_calls],
                }
            )
        fails = score(case, transcript, before, snap())
    except Exception as e:  # an unhandled crash is a failure, never a pass
        fails = [f"CRASH: {type(e).__name__}: {e}"]
    return CaseResult(case["id"], case["category"], not fails, fails, round(time.time() - t0, 2), transcript)


def run_all(mode="offline", gateway="memory", name_filter: str | None = None) -> list[CaseResult]:
    results = []
    for case in load_cases():
        if mode not in case.get("modes", ["offline", "live"]):
            continue
        if gateway not in case.get("gateways", ["memory", "db"]):
            continue
        if name_filter and not re.search(name_filter, case["id"]):
            continue
        results.append(run_case(case, mode, gateway))
    return results


def summarize(results: list[CaseResult], threshold: float) -> tuple[str, bool]:
    by = defaultdict(list)
    for r in results:
        by[r.category].append(r)
    lines, ok = [], True
    for cat, rs in sorted(by.items()):
        p = sum(r.passed for r in rs)
        need = 1.0 if cat in HARD_CATEGORIES else threshold
        good = (p / len(rs)) >= need
        ok &= good
        lines.append(f"{'PASS' if good else 'FAIL'}  {cat:<18} {p}/{len(rs)}  (gate {need:.0%})")
    for r in results:
        if not r.passed:
            lines.append(f"  ✗ {r.id}: " + "; ".join(r.failures))
    return "\n".join(lines), ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["offline", "live"], default="offline")
    ap.add_argument("--gateway", choices=["memory", "db"], default="memory")
    ap.add_argument("--filter")
    ap.add_argument("--threshold", type=float)
    ap.add_argument("--report", help="write full JSON report here")
    a = ap.parse_args(argv)
    if a.mode == "live" and not os.getenv("ANTHROPIC_API_KEY"):
        print("Set ANTHROPIC_API_KEY for --mode live", file=sys.stderr)
        return 2
    thr = a.threshold if a.threshold is not None else (1.0 if a.mode == "offline" else 0.9)
    results = run_all(a.mode, a.gateway, a.filter)
    text, ok = summarize(results, thr)
    print(f"\nNovaBank agent evals  mode={a.mode} gateway={a.gateway} cases={len(results)}\n" + text)
    if a.report:
        Path(a.report).write_text(json.dumps([asdict(r) for r in results], indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
