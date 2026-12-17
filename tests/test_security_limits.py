"""Test batas keamanan: rate limit, ukuran upload, ekstensi, flag simulasi bayar.

Tidak menyentuh Supabase: semua jalur yang diuji berhenti sebelum request jaringan.
"""

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core import ratelimit
from app.core.ratelimit import client_ip, limit
from app.routers.storage import _read_within_limit
from app.services import payment_service, storage_service


def _limit_app() -> TestClient:
    app = FastAPI()

    @app.get("/ping", dependencies=[Depends(limit("test", 3, 60))])
    def ping() -> dict:
        return {"ok": True}

    return TestClient(app)


def test_rate_limit_blocks_fourth_request():
    ratelimit.reset()
    client = _limit_app()
    for _ in range(3):
        assert client.get("/ping").status_code == 200
    blocked = client.get("/ping")
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


def test_rate_limit_per_scope_is_independent():
    ratelimit.reset()
    key = "scope-a:1.2.3.4"
    assert ratelimit._consume(key, 1, 60) == 0
    assert ratelimit._consume(key, 1, 60) > 0
    assert ratelimit._consume("scope-b:1.2.3.4", 1, 60) == 0


def test_client_ip_prefers_proxy_headers():
    request = SimpleNamespace(
        headers={"x-real-ip": "9.9.9.9", "x-forwarded-for": "1.1.1.1, 2.2.2.2"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert client_ip(request) == "9.9.9.9"

    request = SimpleNamespace(
        headers={"x-forwarded-for": "1.1.1.1, 2.2.2.2"}, client=SimpleNamespace(host="127.0.0.1")
    )
    assert client_ip(request) == "2.2.2.2"

    request = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    assert client_ip(request) == "127.0.0.1"


def test_every_bucket_type_has_extension():
    for rules in storage_service._BUCKET_RULES.values():
        for content_type in rules["content_types"]:
            assert content_type in storage_service._EXTENSION_BY_CONTENT_TYPE


def test_unknown_bucket_rejected():
    with pytest.raises(HTTPException) as exc:
        storage_service.bucket_rules("tidak-ada")
    assert exc.value.status_code == 400


def test_disallowed_content_type_rejected_before_upload():
    with pytest.raises(HTTPException) as exc:
        storage_service.upload_file(
            bucket="avatars", user_id="u1", content=b"x", content_type="text/html"
        )
    assert exc.value.status_code == 400


def test_oversized_content_rejected():
    with pytest.raises(HTTPException) as exc:
        storage_service.upload_file(
            bucket="avatars",
            user_id="u1",
            content=b"x" * (storage_service.bucket_rules("avatars")["max_bytes"] + 1),
            content_type="image/png",
        )
    assert exc.value.status_code == 400


class _FakeUpload:
    def __init__(self, payload: bytes, size: int | None = None, chunk: int = 1024):
        self.payload = payload
        self.size = size
        self.chunk = chunk
        self.pos = 0

    async def read(self, n: int = -1) -> bytes:
        step = min(self.chunk, n if n and n > 0 else self.chunk)
        chunk = self.payload[self.pos : self.pos + step]
        self.pos += len(chunk)
        return chunk


def test_router_stops_reading_past_limit():
    file = _FakeUpload(payload=b"a" * 5000, size=None, chunk=512)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_read_within_limit(file, max_bytes=1000))
    assert exc.value.status_code == 400
    assert file.pos <= 1536  # berhenti di chunk pertama yang melewati batas


def test_router_rejects_declared_size_early():
    file = _FakeUpload(payload=b"a" * 10, size=999_999)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_read_within_limit(file, max_bytes=1000))
    assert exc.value.status_code == 400
    assert file.pos == 0


def test_simulate_paid_disabled_by_flag(monkeypatch):
    monkeypatch.setattr(
        payment_service, "get_settings", lambda: SimpleNamespace(payments_simulation_enabled=False)
    )
    with pytest.raises(HTTPException) as exc:
        payment_service.simulate_paid(client=None, user_id="u1", payment_id="p1")
    assert exc.value.status_code == 403
