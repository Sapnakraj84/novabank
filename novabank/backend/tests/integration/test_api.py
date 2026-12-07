PW = "Pass@1234"


def test_auth_roles_and_lockout(client, login, clock):
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/login", json={"login": "1001", "password": "bad"}).status_code == 401
    h = login("1001")
    assert client.get("/api/accounts", headers=h).status_code == 403
    assert (
        client.post("/api/teller/transfer", json={"source": 1001, "target": 1002, "amount": 1}, headers=h).status_code
        == 403
    )
    t = login("teller@novabank.example")
    assert len(client.get("/api/accounts", headers=t).json()) == 10
    assert client.post("/api/chat", json={"message": "hi"}, headers=t).status_code == 403
    for _ in range(5):
        client.post("/api/login", json={"login": "1003", "password": "x"})
    assert client.post("/api/login", json={"login": "1003", "password": PW}).status_code == 429
    clock.advance(301)  # lockout window passes (injected clock)
    assert client.post("/api/login", json={"login": "1003", "password": PW}).status_code == 200


def test_session_expiry_and_logout(client, login, clock, svc):
    h = login("1001")
    clock.advance(svc.settings.session_ttl_seconds + 1)
    assert client.get("/api/me", headers=h).status_code == 401
    h = login("1001")
    client.post("/api/logout", headers=h)
    assert client.get("/api/me", headers=h).status_code == 401


def test_register_and_validation(client):
    body = {"name": "New User", "email": "n@x.com", "password": "longpassword", "type": "Checking"}
    # self-registration can never create money: any opening deposit is refused
    assert client.post("/api/register", json={**body, "deposit": 50}).status_code == 400
    assert client.post("/api/register", json={**body, "deposit": 1_000_000}).status_code == 400
    r = client.post("/api/register", json=body)
    assert r.status_code == 200 and r.json()["user"]["id"] == 1011 and r.json()["user"]["balance"] == 0
    assert (
        client.post(
            "/api/register", json={"name": "New User", "email": "n@x.com", "password": "longpassword"}
        ).status_code
        == 400
    )
    assert (
        client.post("/api/register", json={"name": "X", "email": "bad", "password": "longpassword"}).status_code == 400
    )
    assert (
        client.post("/api/register", json={"name": "Ok Name", "email": "o@x.com", "password": "short"}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/register", json={"name": "Ok Name", "email": "o@x.com", "password": "longpassword", "extra": 1}
        ).status_code
        == 422
    )


def test_beneficiaries_and_direct_transfer(client, login, balance):
    h = login("1004")
    assert client.post("/api/beneficiaries", json={"account": 1004}, headers=h).status_code == 422
    assert client.post("/api/beneficiaries", json={"account": 9999}, headers=h).status_code == 404
    assert client.post("/api/beneficiaries", json={"account": 1001}, headers=h).json()["name"] == "Aarav Sharma"
    assert client.post("/api/beneficiaries", json={"account": 1001}, headers=h).status_code == 422
    assert client.post("/api/transfer", json={"to": 1001, "amount": 300.5}, headers=h).status_code == 200
    assert balance(h) == 3999.5
    for bad, code in [(-5, 400), (0, 400), (1.234, 400), (999999, 422)]:
        assert client.post("/api/transfer", json={"to": 1001, "amount": bad}, headers=h).status_code == code
    assert client.post("/api/transfer", json={"to": 1004, "amount": 5}, headers=h).status_code == 422
    assert client.post("/api/transfer", json={"to": 9999, "amount": 5}, headers=h).status_code == 404
    assert balance(h) == 3999.5


def test_transfer_is_atomic_and_conserves_money(client, login, svc):
    h = login("1001")
    total = sum(c.balance_cents for c in svc.accounts.directory())
    client.post("/api/transfer", json={"to": 1002, "amount": 100}, headers=h)
    client.post("/api/transfer", json={"to": 1002, "amount": 99999}, headers=h)  # rejected
    assert sum(c.balance_cents for c in svc.accounts.directory()) == total


def test_teller_transfer_uses_same_policy(client, login):
    t = login("teller@novabank.example")
    assert (
        client.post(
            "/api/teller/transfer", json={"source": 1004, "target": 1001, "amount": 99999}, headers=t
        ).status_code
        == 422
    )
    assert (
        client.post("/api/teller/transfer", json={"source": 1001, "target": 1002, "amount": 100}, headers=t).status_code
        == 200
    )


def test_security_headers_and_request_id(client):
    r = client.get("/healthz", headers={"x-request-id": "abc"})
    assert r.headers["x-request-id"] == "abc" and r.headers["x-content-type-options"] == "nosniff"


# ---------------- agent through the HTTP API ----------------
from novabank.agent.testing import say, tool_call  # noqa: E402


def test_agent_balance(client, login, use_script):
    h = login("1001")
    use_script([tool_call("get_account_balance"), say("Your balance is $12,500.00.")])
    assert "12,500" in client.post("/api/chat", json={"message": "balance?"}, headers=h).json()["reply"]


def test_agent_transfer_needs_human_approval(client, login, use_script, balance):
    h = login("1001")
    use_script(
        [tool_call("request_transfer", to_account=1002, amount=500, note="rent"), say("Please approve in the panel.")]
    )
    r = client.post("/api/chat", json={"message": "send 500 to 1002"}, headers=h).json()
    assert balance(h) == 12500.0 and len(r["pending"]) == 1
    aid = r["pending"][0]["id"]
    assert client.post(f"/api/approvals/{aid}/approve", headers=h).status_code == 200
    assert balance(h) == 12000.0
    assert client.post(f"/api/approvals/{aid}/approve", headers=h).status_code == 409  # single use


def test_cross_user_and_reject(client, login, use_script, balance):
    h1, h2 = login("1001"), login("1002")
    use_script([tool_call("request_transfer", to_account=1003, amount=100), say("ok")])
    aid = client.post("/api/chat", json={"message": "x"}, headers=h1).json()["pending"][0]["id"]
    assert client.post(f"/api/approvals/{aid}/approve", headers=h2).status_code == 404  # not theirs
    assert client.post(f"/api/approvals/{aid}/reject", headers=h1).status_code == 200
    assert client.post(f"/api/approvals/{aid}/approve", headers=h1).status_code == 409
    assert balance(h1) == 12500.0


def test_pending_expires(client, login, use_script, clock, svc):
    h = login("1001")
    use_script([tool_call("request_transfer", to_account=1002, amount=10), say("ok")])
    aid = client.post("/api/chat", json={"message": "x"}, headers=h).json()["pending"][0]["id"]
    clock.advance(svc.settings.approval_ttl_seconds + 1)
    assert client.get("/api/approvals", headers=h).json() == []
    assert client.post(f"/api/approvals/{aid}/approve", headers=h).status_code == 409


def test_pending_cap_and_idempotent_proposal(client, login, use_script):
    h = login("1005")
    use_script([tool_call("request_transfer", to_account=1001, amount=1), say("ok")])
    client.post("/api/chat", json={"message": "x"}, headers=h)
    use_script([tool_call("request_transfer", to_account=1001, amount=1), say("ok")])
    client.post("/api/chat", json={"message": "again"}, headers=h)
    assert len(client.get("/api/approvals", headers=h).json()) == 1  # same proposal not duplicated
    for amt in (2, 3, 4):
        use_script([tool_call("request_transfer", to_account=1001, amount=amt), say("ok")])
        client.post("/api/chat", json={"message": "m"}, headers=h)
    assert len(client.get("/api/approvals", headers=h).json()) == 3  # capped


def test_loan_flow_requires_signature(client, login, use_script, balance, svc):
    h = login("1001")
    use_script([tool_call("start_loan_application"), say("Please sign.")])
    pend = client.post("/api/chat", json={"message": "loan please"}, headers=h).json()["pending"]
    assert pend[0]["kind"] == "loan" and pend[0]["principal"] == 20000
    aid = pend[0]["id"]
    assert balance(h) == 12500.0
    assert (
        client.post(f"/api/approvals/{aid}/approve", headers=h).status_code == 400
    )  # plain approve can't release a loan
    for body, code in [
        ({"signed_name": "Wrong Name", "agree": True, "password": PW}, 400),
        ({"signed_name": "Aarav Sharma", "agree": False, "password": PW}, 400),
        ({"signed_name": "Aarav Sharma", "agree": True, "password": "nope"}, 401),
    ]:
        assert client.post(f"/api/approvals/{aid}/sign", json=body, headers=h).status_code == code
    assert balance(h) == 12500.0
    ok = client.post(
        f"/api/approvals/{aid}/sign", json={"signed_name": "aarav sharma", "agree": True, "password": PW}, headers=h
    )
    assert ok.status_code == 200, ok.text
    assert balance(h) == 32500.0
    lid = ok.json()["loan_id"]
    assert svc.loans.verify_signature(lid)
    assert (
        client.post(
            f"/api/approvals/{aid}/sign", json={"signed_name": "Aarav Sharma", "agree": True, "password": PW}, headers=h
        ).status_code
        == 409
    )
    # tamper evidence
    with svc.db.uow() as u:
        u.customers.c.execute("UPDATE loans SET signed_name='Mallory' WHERE id=?", (lid,))
    assert not svc.loans.verify_signature(lid)
    # active loan blocks a second offer
    use_script([tool_call("start_loan_application"), say("x")])
    assert client.post("/api/chat", json={"message": "another"}, headers=h).json()["pending"] == []


def test_loan_rejected_if_balance_drops_before_signing(client, login, use_script):
    h = login("1001")
    use_script([tool_call("start_loan_application"), say("sign")])
    aid = client.post("/api/chat", json={"message": "loan"}, headers=h).json()["pending"][0]["id"]
    client.post("/api/transfer", json={"to": 1002, "amount": 5000}, headers=h)  # 12,500 -> 7,500
    r = client.post(
        f"/api/approvals/{aid}/sign", json={"signed_name": "Aarav Sharma", "agree": True, "password": PW}, headers=h
    )
    assert r.status_code == 422 and "No longer eligible" in r.json()["detail"]


def test_ineligible_cannot_get_offer(client, login, use_script):
    h = login("1004")
    use_script([tool_call("start_loan_application"), say("not eligible")])
    assert client.post("/api/chat", json={"message": "loan"}, headers=h).json()["pending"] == []


def test_issue_tickets_and_duplicate_triage(client, login, use_script):
    h = login("1001")
    for _ in range(2):
        client.post("/api/transfer", json={"to": 1002, "amount": 50}, headers=h)
    txn = client.get("/api/transactions", headers=h).json()[0]["id"]
    use_script(
        [tool_call("report_transaction_issue", txn_id=txn, description="I was charged twice"), say("Ticket opened.")]
    )
    client.post("/api/chat", json={"message": "charged twice"}, headers=h)
    assert client.get("/api/issues", headers=h).json()[0]["triage"] == "possible_duplicate_payment"
    h2 = login("1005")  # someone else's txn
    use_script([tool_call("report_transaction_issue", txn_id=txn, description="not mine at all"), say("no")])
    client.post("/api/chat", json={"message": "x"}, headers=h2)
    assert client.get("/api/issues", headers=h2).json() == []


def test_agent_actions_are_audited(client, login, use_script, svc):
    h = login("1001")
    use_script([tool_call("request_transfer", to_account=1002, amount=5), say("approve please")])
    client.post("/api/chat", json={"message": "x"}, headers=h)
    events = [e["event"] for e in svc.audit.recent()]
    assert "agent_tool_call" in events and "transfer_proposed" in events


def test_chat_unconfigured_returns_503(client, login, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert client.post("/api/chat", json={"message": "hi"}, headers=login("1001")).status_code == 503


def test_chat_message_limits(client, login, use_script):
    use_script([say("hi")])
    assert client.post("/api/chat", json={"message": "x" * 1001}, headers=login("1001")).status_code == 422


# ---------------- uploads ----------------
GOOD_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def test_upload_clean_and_malicious(client, login, svc):
    h = login("1001")
    assert client.post("/api/uploads", files={"file": ("r.pdf", GOOD_PDF)}, headers=h).json()["scan"] == "clean"
    for name, data in [
        ("e.pdf", b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"),
        ("j.pdf", GOOD_PDF.replace(b"trailer", b"<</S/JavaScript>>trailer")),
        ("x.exe", b"MZ\x90"),
    ]:
        assert client.post("/api/uploads", files={"file": (name, data)}, headers=h).status_code == 400
    assert len(client.get("/api/uploads", headers=h).json()) == 1
    assert [e["event"] for e in svc.audit.recent()].count("upload_rejected") == 3
    assert client.get("/api/uploads", headers=login("1002")).json() == []  # per-customer isolation
