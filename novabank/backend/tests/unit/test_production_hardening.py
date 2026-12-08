"""Deployment blockers: each fix has a test so it cannot quietly regress."""

import httpx
import pytest
from fakeredis import FakeRedis
from fastapi.testclient import TestClient

from novabank.api.app import create_app
from novabank.api.deps import client_ip
from novabank.config import Settings
from novabank.errors import RateLimited, ServiceUnavailable, UploadRejected
from novabank.infra.db import POSTGRES_SCHEMA, Database
from novabank.infra.redis_throttle import RedisLoginThrottle
from novabank.infra.security import load_secret
from novabank.services.container import build_services
from novabank.uploads.scanner import HttpScanRule, ScanContext, UploadScanner
from novabank.uploads.storage import BlobFileStore, InMemoryFileStore, SupabaseFileStore

PROD = {
    "SUPABASE_URL": "https://abc.supabase.co",
    "SUPABASE_SERVICE_ROLE_KEY": "svc",
    "NOVABANK_ENV": "production",
    "NOVABANK_SECRET": "s" * 40,
    "DATABASE_URL": "postgresql://u:p@h/db",
    "REDIS_URL": "redis://h:6379",
    "SCANNER_URL": "https://scan.example",
    "ORIGIN_SECRET": "o" * 32,
}


def prod_env(monkeypatch, **changes):
    for k in ("NOVABANK_SEED_DEMO", "NOVABANK_MAX_OPENING_DEPOSIT_CENTS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in {**PROD, **changes}.items():
        monkeypatch.setenv(k, v) if v is not None else monkeypatch.delenv(k, raising=False)


# ---------------- configuration ----------------
def test_production_config_is_valid_and_safe_by_default(monkeypatch):
    prod_env(monkeypatch)
    s = Settings.from_env()
    assert s.is_production and not s.seed_demo and s.trust_proxy_headers
    assert s.max_opening_deposit_cents == 0 and s.max_upload_bytes == 4 * 1024 * 1024


@pytest.mark.parametrize("missing", ["NOVABANK_SECRET", "DATABASE_URL", "REDIS_URL", "SCANNER_URL", "ORIGIN_SECRET"])
def test_production_refuses_to_start_without_each_backing_service(monkeypatch, missing):
    prod_env(monkeypatch, **{missing: None})
    with pytest.raises(RuntimeError, match=missing):
        Settings.from_env()


def test_production_needs_a_file_store_but_either_one_will_do(monkeypatch):
    prod_env(monkeypatch, SUPABASE_URL=None)
    with pytest.raises(RuntimeError, match="file store"):
        Settings.from_env()
    prod_env(monkeypatch, SUPABASE_URL=None, SUPABASE_SERVICE_ROLE_KEY=None, BLOB_READ_WRITE_TOKEN="tok")
    assert Settings.from_env().blob_token == "tok"


def test_production_rejects_demo_seeding_weak_secret_and_deposits(monkeypatch):
    prod_env(monkeypatch, NOVABANK_SEED_DEMO="1")
    with pytest.raises(RuntimeError, match="seeding"):
        Settings.from_env()
    prod_env(monkeypatch, NOVABANK_SECRET="short")
    with pytest.raises(RuntimeError, match="32"):
        Settings.from_env()
    prod_env(monkeypatch, NOVABANK_MAX_OPENING_DEPOSIT_CENTS="100")
    with pytest.raises(RuntimeError, match="deposit"):
        Settings.from_env()


def test_development_defaults_stay_easy(monkeypatch):
    for k in PROD:
        monkeypatch.delenv(k, raising=False)
    s = Settings.from_env()
    assert not s.is_production and s.seed_demo and s.database_url is None


def test_secret_is_never_generated_in_production(tmp_path):
    with pytest.raises(RuntimeError):
        load_secret(None, str(tmp_path / "x.db"), allow_generate=False)
    assert not (tmp_path / ".secret").exists()
    assert load_secret("abc", str(tmp_path / "x.db"), allow_generate=False) == b"abc"


def test_registration_cannot_create_money_even_if_configured_off(svc):
    from novabank.errors import ValidationError

    with pytest.raises(ValidationError):
        svc.auth.register("New Person", "np@x.com", "longpassword", "Savings", 1)
    assert svc.auth.register("New Person", "np@x.com", "longpassword", "Savings", 0).balance_cents == 0


def test_seeding_can_be_disabled(tmp_path):
    s = Settings(db_path=str(tmp_path / "n.db"), upload_dir=str(tmp_path / "u"), secret="x", seed_demo=False)
    svc = build_services(s, store=InMemoryFileStore())
    with svc.db.uow() as u:
        assert u.customers.count() == 0


# ---------------- Postgres schema ----------------
def test_postgres_schema_is_derived_correctly():
    assert "AUTOINCREMENT" not in POSTGRES_SCHEMA and " REAL" not in POSTGRES_SCHEMA
    assert POSTGRES_SCHEMA.count("seq BIGSERIAL") == 5
    assert "id BIGSERIAL PRIMARY KEY" in POSTGRES_SCHEMA  # audit_log
    assert Database("postgresql://x/y").postgres and not Database("/tmp/a.db").postgres


# ---------------- Redis throttle ----------------
def test_redis_throttle_locks_out_and_resets_across_instances():
    r = FakeRedis()
    a = RedisLoginThrottle(r, 3, 300)
    b = RedisLoginThrottle(r, 3, 300)  # a second serverless instance sharing Redis
    for _ in range(3):
        a.failed("who@x.com")
    with pytest.raises(RateLimited):
        b.check("who@x.com")
    b.check("someone-else@x.com")
    a.succeeded("who@x.com")
    b.check("who@x.com")
    assert all(b"who@x.com" not in k for k in r.keys("*"))  # hashed keys


def test_redis_throttle_window_expires():
    r = FakeRedis()
    t = RedisLoginThrottle(r, 1, 300)
    t.failed("k")
    assert 0 < r.ttl(next(iter(r.keys("*")))) <= 300


# ---------------- Blob store ----------------
def test_blob_store_writes_private_non_overwriting_random_names():
    calls = []
    store = BlobFileStore("uploads", put=lambda *a, **k: calls.append((a, k)))
    store.save("../../evil/abc123.pdf", b"data")
    ((args, kw),) = calls
    assert args == ("uploads/abc123.pdf", b"data")  # path traversal stripped
    assert kw["access"] == "private" and kw["allow_overwrite"] is False
    assert kw["content_type"] == "application/octet-stream"


def test_container_picks_blob_store_when_token_set(tmp_path, monkeypatch):
    s = Settings(db_path=str(tmp_path / "b.db"), upload_dir=str(tmp_path / "u"), secret="x", blob_token="t")
    svc = build_services(s)
    assert type(svc.documents._store).__name__ == "BlobFileStore"


def test_supabase_store_posts_private_non_overwriting_object():
    seen = {}

    def h(req):
        seen.update(url=str(req.url), headers=dict(req.headers), body=req.content)
        return httpx.Response(200, json={"Key": "uploads/abc.pdf"})

    store = SupabaseFileStore(
        "https://abc.supabase.co/", "svc", "uploads", client=httpx.Client(transport=httpx.MockTransport(h))
    )
    store.save("../../x/abc.pdf", b"data")
    assert seen["url"] == "https://abc.supabase.co/storage/v1/object/uploads/abc.pdf"  # traversal stripped
    assert seen["headers"]["x-upsert"] == "false" and seen["headers"]["authorization"] == "Bearer svc"
    assert seen["headers"]["content-type"] == "application/octet-stream" and seen["body"] == b"data"


@pytest.mark.parametrize("resp", [httpx.Response(400), httpx.Response(401), httpx.Response(409), httpx.Response(500)])
def test_supabase_store_errors_are_raised_not_swallowed(resp):
    store = SupabaseFileStore(
        "https://x.supabase.co", "k", client=httpx.Client(transport=httpx.MockTransport(lambda r: resp))
    )
    with pytest.raises(ServiceUnavailable):
        store.save("a.pdf", b"x")


def test_supabase_store_network_failure_is_an_error():
    def boom(req):
        raise httpx.ConnectError("down")

    store = SupabaseFileStore("https://x.supabase.co", "k", client=httpx.Client(transport=httpx.MockTransport(boom)))
    with pytest.raises(ServiceUnavailable):
        store.save("a.pdf", b"x")


def test_container_prefers_supabase_when_configured(tmp_path):
    s = Settings(
        db_path=str(tmp_path / "s.db"),
        upload_dir=str(tmp_path / "u"),
        secret="x",
        supabase_url="https://x.supabase.co",
        supabase_service_key="k",
        blob_token="t",
    )
    assert type(build_services(s).documents._store).__name__ == "SupabaseFileStore"


# ---------------- HTTP scanner ----------------
def _rule(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpScanRule("https://scan.example", "tok", client=client)


CTX = ScanContext("a.pdf", ".pdf", b"%PDF-1.4")


def test_http_scanner_clean_passes_and_sends_bearer_token():
    seen = {}

    def h(req):
        seen["auth"], seen["url"] = req.headers["authorization"], str(req.url)
        return httpx.Response(200, json={"status": "clean"})

    _rule(h).check(CTX)
    assert seen == {"auth": "Bearer tok", "url": "https://scan.example/scan"}


@pytest.mark.parametrize(
    "resp",
    [
        httpx.Response(200, json={"status": "infected"}),
        httpx.Response(200, json={"status": "weird"}),
        httpx.Response(200, json=["clean"]),
        httpx.Response(200, text="not json"),
        httpx.Response(500, json={"status": "clean"}),
        httpx.Response(401),
    ],
)
def test_http_scanner_fails_closed_on_anything_but_clean(resp):
    with pytest.raises(UploadRejected):
        _rule(lambda req: resp).check(CTX)


def test_http_scanner_fails_closed_on_network_error():
    def boom(req):
        raise httpx.ConnectError("down")

    with pytest.raises(UploadRejected, match="unavailable"):
        _rule(boom).check(CTX)


def test_scanner_default_uses_http_service_over_clamd():
    sc = UploadScanner.default(1000, "clam", 3310, "https://scan.example", "t")
    assert [type(r).__name__ for r in sc._rules][-1] == "HttpScanRule"


# ---------------- gateway lock + client IP ----------------
def test_origin_secret_blocks_direct_api_calls(tmp_path):
    s = Settings(db_path=str(tmp_path / "o.db"), upload_dir=str(tmp_path / "u"), secret="x", origin_secret="gw-secret")
    with TestClient(create_app(build_services(s, store=InMemoryFileStore()))) as c:
        assert c.get("/healthz").status_code == 200  # monitors stay open
        assert c.post("/api/login", json={"login": "1001", "password": "x"}).status_code == 403
        r = c.post("/api/login", json={"login": "1001", "password": "x"}, headers={"x-origin-secret": "wrong"})
        assert r.status_code == 403
        r = c.post("/api/login", json={"login": "1001", "password": "x"}, headers={"x-origin-secret": "gw-secret"})
        assert r.status_code == 401  # reached the app


class _Req:
    def __init__(self, headers, host="10.0.0.1"):
        self.headers, self.client = headers, type("C", (), {"host": host})()


def test_client_ip_trusts_forwarded_header_only_when_enabled():
    req = _Req({"x-forwarded-for": "203.0.113.9, 10.1.1.1"})
    assert client_ip(req, True) == "203.0.113.9"
    assert client_ip(req, False) == "10.0.0.1"  # spoofable header ignored without a trusted gateway
    assert (
        client_ip(_Req({"x-vercel-forwarded-for": "198.51.100.7", "x-forwarded-for": "1.1.1.1"}), True)
        == "198.51.100.7"
    )
    assert client_ip(_Req({}), True) == "10.0.0.1"
