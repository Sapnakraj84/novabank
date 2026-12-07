"""Architecture fitness tests: dependency rules and the 'agent cannot move money' guarantee."""

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2] / "novabank"


def imports_of(path: pathlib.Path) -> set[str]:
    tree, out = ast.parse(path.read_text()), set()
    pkg = ".".join(["novabank"] + list(path.relative_to(ROOT).parts[:-1]))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                base = pkg.split(".")
                base = base[: len(base) - (n.level - 1)]
                out.add(".".join(base + ([n.module] if n.module else [])))
                out |= {".".join(base + ([n.module] if n.module else []) + [a.name]) for a in n.names}
            else:
                out.add(n.module or "")
    return out


def files(sub: str, exclude=()):
    return [p for p in (ROOT / sub).rglob("*.py") if p.name not in exclude]


def violations(paths, forbidden_prefixes):
    bad = []
    for p in paths:
        for imp in imports_of(p):
            if any(imp == f or imp.startswith(f + ".") for f in forbidden_prefixes):
                bad.append(f"{p.relative_to(ROOT)} imports {imp}")
    return bad


def test_domain_is_pure():
    assert not violations(
        files("domain"),
        [
            "novabank.infra",
            "novabank.services",
            "novabank.api",
            "novabank.agent",
            "novabank.uploads",
            "sqlite3",
            "fastapi",
            "langchain",
            "langchain_core",
            "langgraph",
        ],
    )


def test_infra_does_not_depend_on_upper_layers():
    assert not violations(
        files("infra"), ["novabank.services", "novabank.api", "novabank.agent", "fastapi", "langchain"]
    )


def test_services_do_not_depend_on_api_or_agent():
    assert not violations(files("services"), ["novabank.api", "novabank.agent", "fastapi", "langchain", "langgraph"])


CORE_AGENT = ["ports.py", "tools.py", "guardrails.py", "runtime.py", "prompts.py", "testing.py"]


def test_agent_core_depends_only_on_ports_and_domain():
    paths = [ROOT / "agent" / f for f in CORE_AGENT]
    assert not violations(paths, ["novabank.services", "novabank.infra", "novabank.api", "sqlite3", "fastapi"])


def test_in_memory_gateway_is_standalone():
    assert not violations(
        [ROOT / "agent" / "memory_gateway.py"], ["novabank.services", "novabank.infra", "novabank.api", "sqlite3"]
    )


EXECUTING = {
    "approve_transfer",
    "sign",
    "transfer",
    "execute_in",
    "reject",
    "adjust_balance",
    "set_status",
    "create",
    "load_pending",
    "verify_signature",
    "mark_legitimate",
    "report_fraud",
    "rescan",
    "on_transfer",
    "login",
    "register",
}


def test_services_gateway_only_calls_read_or_propose_methods():
    tree = ast.parse((ROOT / "agent" / "gateway.py").read_text())
    used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not (used & EXECUTING), used & EXECUTING


def test_port_has_no_executing_capability():
    from novabank.agent.ports import AgentGateway

    methods = {m for m in dir(AgentGateway) if not m.startswith("_")}
    assert methods == {
        "get_balance_cents",
        "open_fraud_alerts",
        "recent_transactions",
        "loan_eligibility",
        "propose_transfer",
        "propose_loan",
        "report_issue",
    }
    assert not any(
        w in m for m in methods for w in ("execute", "approve", "sign", "disburse", "dismiss", "resolve", "confirm")
    )


def test_agent_tool_set_is_exactly_the_allowlist():
    from novabank.agent.memory_gateway import InMemoryGateway
    from novabank.agent.runtime import BankingAgent
    from novabank.agent.testing import KeywordModel

    names = {t.name for t in BankingAgent(KeywordModel(), InMemoryGateway()).tools}
    assert names == {
        "get_account_balance",
        "list_fraud_alerts",
        "list_recent_transactions",
        "check_loan_eligibility",
        "request_transfer",
        "start_loan_application",
        "report_transaction_issue",
    }


def test_routers_do_not_touch_repositories_or_sql():
    assert not violations(files("api/routers"), ["novabank.infra", "sqlite3"])


def test_only_the_composition_root_builds_concrete_services():
    allowed = {"container.py"}
    for p in files("api") + files("agent"):
        if p.name in allowed:
            continue
        src = p.read_text()
        assert "ScryptHasher(" not in src and "Database(" not in src, p
