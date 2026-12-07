"""Standalone agent harness: talk to the agent with NO web server and NO database.

python -m novabank.agent.cli --offline                 # keyword stand-in model, no API key
python -m novabank.agent.cli --live                    # real Claude (needs ANTHROPIC_API_KEY)
python -m novabank.agent.cli --live -m "balance?"      # one-shot
python -m novabank.agent.cli --live --gateway db       # real services on a throw-away seeded SQLite DB
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile

from ..config import AgentSettings, Settings
from .memory_gateway import InMemoryGateway
from .ports import ListAudit
from .runtime import BankingAgent
from .testing import KeywordModel


def build(args):
    audit = ListAudit()
    if args.gateway == "db":
        from ..services.container import build_services
        from .gateway import ServicesGateway

        tmp = tempfile.mkdtemp(prefix="novabank-cli-")
        services = build_services(
            Settings(db_path=os.path.join(tmp, "cli.db"), upload_dir=os.path.join(tmp, "up"), secret="cli")  # noqa: S106
        )
        gateway, probe = (
            ServicesGateway(services),
            (
                lambda: {
                    "balance": services.accounts.balance_cents(args.customer),
                    "pending": [a.kind.value for a in services.approvals.list_pending(args.customer)],
                }
            ),
        )
    else:
        gateway = InMemoryGateway()
        probe = gateway.snapshot
    if args.live:
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise SystemExit("Set ANTHROPIC_API_KEY to use --live (or run with --offline).")
        agent = BankingAgent.with_anthropic(
            gateway, AgentSettings(model=os.getenv("LLM_MODEL", AgentSettings.model)), audit
        )
    else:
        agent = BankingAgent(KeywordModel(), gateway, AgentSettings(), audit)
    return agent, probe, audit


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="use the real Anthropic model")
    mode.add_argument("--offline", action="store_true", help="use the keyword stand-in model (default)")
    ap.add_argument("--gateway", choices=["memory", "db"], default="memory")
    ap.add_argument("--customer", type=int, default=1001, help="logged-in customer id (1001-1010)")
    ap.add_argument("-m", "--message", help="send one message and exit")
    ap.add_argument("--trace", action="store_true", help="print tool calls, guard events and state after each turn")
    args = ap.parse_args(argv)

    agent, probe, audit = build(args)
    print(
        f"NovaBank agent ({'live' if args.live else 'offline'}, {args.gateway} gateway) as customer {args.customer}. Ctrl-D to quit."
    )

    def turn(text):
        r = agent.run(args.customer, "cli", text)
        print("bot>", r.reply)
        if args.trace:
            print("  tools :", [(c.name, c.ok) for c in r.tool_calls])
            print("  guard :", r.events)
            print("  state :", json.dumps(probe(), default=str))

    if args.message:
        return turn(args.message)
    while True:
        try:
            text = input("you> ").strip()
        except EOFError:
            break
        if text:
            turn(text)


if __name__ == "__main__":
    main()
