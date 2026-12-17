"""Test guard catatan sesi: hanya psikolog pemilik, hanya sesi aktif."""

from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.schemas.session_note import SessionNoteIn
from app.services import session_note_service


class _Response:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, table, store):
        self.table_name = table
        self.store = store
        self._upsert_body = None

    def select(self, *args, **kwargs):
        return self

    def eq(self, *args, **kwargs):
        return self

    def in_(self, *args, **kwargs):
        return self

    def maybe_single(self):
        return self

    def upsert(self, body, on_conflict=None):
        self._upsert_body = body
        return self

    def execute(self):
        if self._upsert_body is not None:
            self.store.setdefault("upserted", []).append(self._upsert_body)
            now = datetime.now(timezone.utc)
            return _Response(
                [
                    {
                        "id_note": "n1",
                        "id_appointment": self._upsert_body["id_appointment"],
                        "id_psychologist": self._upsert_body["id_psychologist"],
                        "catatan": self._upsert_body["catatan"],
                        "created_at": now,
                        "updated_at": now,
                    }
                ]
            )
        return _Response(self.store.get(self.table_name))


class _FakeClient:
    def __init__(self, store):
        self.store = store

    def table(self, name):
        return _Query(name, self.store)


def _client(*, psychologist="ps1", appointment_psychologist="ps1", status="CONFIRMED"):
    return _FakeClient(
        {
            "psychologists": {"id_psychologist": psychologist} if psychologist else None,
            "psychologist_appointments": {
                "id_appointment": "a1",
                "id_psychologist": appointment_psychologist,
                "status": status,
            },
        }
    )


def test_non_psychologist_cannot_write():
    with pytest.raises(HTTPException) as exc:
        session_note_service.upsert_note(_client(psychologist=None), "u1", "a1", "Catatan")
    assert exc.value.status_code == 403


def test_other_psychologist_cannot_write():
    with pytest.raises(HTTPException) as exc:
        session_note_service.upsert_note(
            _client(appointment_psychologist="ps2"), "u2", "a1", "Catatan"
        )
    assert exc.value.status_code == 403


def test_pending_appointment_cannot_get_note():
    with pytest.raises(HTTPException) as exc:
        session_note_service.upsert_note(_client(status="PENDING"), "u1", "a1", "Catatan")
    assert exc.value.status_code == 400


def test_empty_note_rejected():
    with pytest.raises(HTTPException) as exc:
        session_note_service.upsert_note(_client(), "u1", "a1", "   ")
    assert exc.value.status_code == 400


def test_owner_can_upsert_and_text_is_trimmed():
    client = _client()
    note = session_note_service.upsert_note(client, "u1", "a1", "  Klien lebih tenang.  ")
    assert note["catatan"] == "Klien lebih tenang."
    assert client.store["upserted"][0] == {
        "id_appointment": "a1",
        "id_psychologist": "ps1",
        "catatan": "Klien lebih tenang.",
    }


def test_schema_enforces_length_and_required():
    with pytest.raises(ValidationError):
        SessionNoteIn(catatan="")
    with pytest.raises(ValidationError):
        SessionNoteIn(catatan="x" * 5001)
    assert SessionNoteIn(catatan="ok").catatan == "ok"
