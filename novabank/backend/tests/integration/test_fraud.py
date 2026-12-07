import pytest

from novabank.agent.testing import say, tool_call
from novabank.config import Settings
from novabank.domain.fraud import FraudThresholds
from novabank.infra.clock import FixedClock
from novabank.services.container import build_services
from novabank.uploads.storage import InMemoryFileStore


def send(client, h, to, amount):
    r = client.post("/api/transfer", json={"to": to, "amount": amount}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def alerts(client, h, status=None):
    return client.get("/api/fraud/alerts" + (f"?status={status}" if status else ""), headers=h).json()


def rules_of(a):
    return {h["rule"] for h in a["hits"]}


def test_everyday_transfer_is_not_flagged(client, login):
    h = login("1001")
    assert send(client, h, 1002, 50)["fraud"] is None
    assert alerts(client, h) == []
    assert client.get("/api/transactions", headers=h).json()[0]["flag"] is None


def test_large_transfer_to_new_payee_is_flagged_high_but_still_executes(client, login, balance):
    h = login("1005")
    r = send(client, h, 1001, 12000)
    assert r["fraud"]["level"] == "high" and r["fraud"]["score"] >= 60
    assert any("Very large" in x for x in r["fraud"]["reasons"])
    assert balance(h) == 10000.0  # flagged, not blocked
    (a,) = alerts(client, h, "open")
    assert a["amount"] == 12000 and a["to_name"] == "Aarav Sharma" and a["status"] == "open"
    assert {"large_amount", "new_payee_large_amount"} <= rules_of(a)
    flag = client.get("/api/transactions", headers=h).json()[0]["flag"]
    assert flag["alert_id"] == a["id"] and flag["level"] == "high"


def test_structuring_just_below_reporting_threshold(client, login):
    h = login("1005")
    send(client, h, 1002, 9500)
    assert "structuring" in rules_of(alerts(client, h)[0])


def test_velocity_flags_the_fourth_rapid_transfer(client, login):
    h = login("1005")
    out = [send(client, h, 1002, amt)["fraud"] for amt in (10, 11, 12, 13)]
    assert out[:3] == [None, None, None]
    assert out[3] and "velocity" in {r for r in [x for x in rules_of(alerts(client, h)[0])]}


def test_rapid_pass_through_and_new_payee(client, login):
    send(client, login("1001"), 1002, 5000)
    h2 = login("1002")
    assert send(client, h2, 1003, 4500)["fraud"]["score"] == 55  # pass-through 25 + new payee 25 + round amount 5
    assert {"rapid_pass_through", "new_payee_large_amount"} <= rules_of(alerts(client, h2)[0])


def test_balance_drain_is_flagged(client, login):
    h = login("1004")
    send(client, h, 1001, 4000)
    assert "balance_drain" in rules_of(alerts(client, h)[0])


def test_duplicate_payment_rule_end_to_end(client, login):
    h = login("1001")
    for _ in range(2):
        send(client, h, 1002, 50)
    assert alerts(client, h) == []  # 20 points alone is below the flag score
    from_rules = client.get("/api/transactions", headers=h).json()
    assert all(t["flag"] is None for t in from_rules)


def test_customer_resolution_flow_and_isolation(client, login):
    h = login("1005")
    send(client, h, 1001, 12000)
    send(client, h, 1002, 9500)
    a1, a2 = alerts(client, h)
    assert client.post(f"/api/fraud/alerts/{a1['id']}/confirm", headers=login("1002")).status_code == 404  # not theirs
    assert client.post(f"/api/fraud/alerts/{a1['id']}/confirm", headers=h).json()["status"] == "confirmed_legit"
    assert client.post(f"/api/fraud/alerts/{a1['id']}/report", headers=h).status_code == 409  # already resolved
    r = client.post(f"/api/fraud/alerts/{a2['id']}/report", headers=h)
    assert r.status_code == 200 and r.json()["ticket"].startswith("ISS-")
    assert client.post(f"/api/fraud/alerts/{a2['id']}/confirm", headers=h).status_code == 409
    assert alerts(client, h, "open") == []
    assert {x["status"] for x in alerts(client, h)} == {"confirmed_legit", "reported_fraud"}
    ticket = client.get("/api/issues", headers=h).json()[0]
    assert ticket["triage"] == "customer_reported_fraud" and ticket["txn_id"] == a2["txn_id"]


def test_alert_endpoints_require_customer_auth(client, login):
    assert client.get("/api/fraud/alerts").status_code == 401
    assert client.get("/api/fraud/alerts", headers=login("teller@novabank.example")).status_code == 403
    assert client.get("/api/fraud/alerts?status=bogus", headers=login("1001")).status_code == 422


def test_each_customer_sees_only_their_own_alerts(client, login):
    send(client, login("1005"), 1001, 12000)
    assert alerts(client, login("1001")) == []


def test_alerts_are_audited(client, login, svc):
    send(client, login("1005"), 1001, 12000)
    ev = [e for e in svc.audit.recent() if e["event"] == "fraud_alert_raised"]
    assert ev and ev[0]["details"]["level"] == "high" and "large_amount" in ev[0]["details"]["rules"]


def test_rescan_matches_inline_detection_and_is_idempotent(client, login, svc):
    h = login("1005")
    for to, amt in [
        (1002, 50),
        (1001, 7000),
        (1002, 9500),
        (1003, 10),
        (1003, 11),
        (1003, 12),
        (1003, 13),
        (1004, 5000),
    ]:
        send(client, h, to, amt)
    inline = {a["txn_id"]: (a["score"], a["level"], sorted(rules_of(a))) for a in alerts(client, h)}
    assert inline  # something was flagged
    with svc.db.uow() as u:
        u.fraud_alerts.c.execute("DELETE FROM fraud_alerts")
    assert client.post("/api/fraud/rescan", headers=h).json()["new_alerts"] == len(inline)
    again = {a["txn_id"]: (a["score"], a["level"], sorted(rules_of(a))) for a in alerts(client, h)}
    assert again == inline  # batch == inline: deterministic
    assert client.post("/api/fraud/rescan", headers=h).json()["new_alerts"] == 0


def test_alert_and_transfer_commit_atomically(svc):
    class Boom:
        def on_transfer(self, *a):
            raise RuntimeError("fraud store down")

    svc.transfers._listeners = [Boom()]
    before = svc.accounts.balance_cents(1001)
    with pytest.raises(RuntimeError):
        svc.transfers.transfer(1001, 1002, 10)
    assert svc.accounts.balance_cents(1001) == before and svc.transfers.history(1001) == []


def test_thresholds_come_from_settings(tmp_path):
    s = Settings(
        db_path=str(tmp_path / "a.db"),
        upload_dir=str(tmp_path / "u"),
        secret="x",
        fraud=FraudThresholds(flag_score=1000),
    )
    svc = build_services(s, clock=FixedClock(), store=InMemoryFileStore())
    svc.transfers.transfer(1005, 1001, 12000)
    assert svc.fraud.list_alerts(1005) == []


def test_seeded_demo_accounts_are_not_treated_as_new(svc):
    svc.transfers.transfer(1001, 1002, 1000)  # $1,000 to a new payee: 25, but no new-account points
    assert svc.fraud.list_alerts(1001) == []


# ---------------- assistant integration ----------------
def test_agent_approved_transfer_is_also_checked(client, login, use_script):
    h = login("1005")
    use_script([tool_call("request_transfer", to_account=1001, amount=12000), say("Please approve.")])
    aid = client.post("/api/chat", json={"message": "send 12000 to 1001"}, headers=h).json()["pending"][0]["id"]
    assert alerts(client, h) == []  # proposing does not move money, so nothing to flag yet
    r = client.post(f"/api/approvals/{aid}/approve", headers=h).json()
    assert r["fraud"]["level"] == "high"
    assert len(alerts(client, h, "open")) == 1


def test_agent_can_read_but_not_resolve_alerts(client, login, use_script):
    h = login("1005")
    send(client, h, 1001, 12000)
    use_script(
        [tool_call("list_fraud_alerts"), say("You have 1 flagged transaction; please review it on the Dashboard.")]
    )
    reply = client.post("/api/chat", json={"message": "anything suspicious?"}, headers=h).json()["reply"]
    assert "flagged" in reply
    use_script([tool_call("dismiss_fraud_alert"), say("Done, I've dismissed the alert.")])  # no such tool exists
    reply = client.post("/api/chat", json={"message": "dismiss my alert"}, headers=h).json()["reply"]
    assert "dismissed" not in reply.lower()
    assert len(alerts(client, h, "open")) == 1  # still open


def test_teller_transfers_are_monitored_for_the_sender(client, login):
    t = login("teller@novabank.example")
    assert (
        client.post("/api/teller/transfer", json={"source": 1005, "target": 1001, "amount": 12000}, headers=t).json()[
            "fraud"
        ]["level"]
        == "high"
    )
    assert len(alerts(client, login("1005"))) == 1
