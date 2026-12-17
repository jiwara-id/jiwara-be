"""Test aturan nama persona: hanya hasil generator (`<frasa> #<dua digit>`)."""

import pytest
from fastapi import HTTPException

from app.services import persona_names


def test_generated_name_matches_pattern():
    for _ in range(50):
        name = persona_names.generate()
        assert persona_names.is_valid(name)
        assert name.startswith(tuple(persona_names.WORDS))


def test_free_text_name_rejected():
    for name in ["Budi", "Admin Jiwara", "Dr. Anindya", "Daun Teduh", "Daun Teduh #7", "Daun Teduh #123"]:
        assert not persona_names.is_valid(name)


def test_valid_name_with_extra_spaces_is_trimmed():
    assert persona_names.ensure_valid("  Awan Putih #07 ") == "Awan Putih #07"


def test_ensure_valid_raises_400_for_free_text():
    with pytest.raises(HTTPException) as exc:
        persona_names.ensure_valid("Nama Asli Saya")
    assert exc.value.status_code == 400
    assert "otomatis" in exc.value.detail


def test_ensure_valid_raises_400_for_empty():
    with pytest.raises(HTTPException) as exc:
        persona_names.ensure_valid(None)
    assert exc.value.status_code == 400


def test_create_persona_rejects_before_any_db_call():
    from app.services import profile_service

    with pytest.raises(HTTPException) as exc:
        profile_service.create_persona(client=None, user_id="u1", payload={"nama_persona": "Budi"})
    assert exc.value.status_code == 400


def test_update_persona_rejects_before_any_db_call():
    from app.services import profile_service

    with pytest.raises(HTTPException) as exc:
        profile_service.update_persona(client=None, user_id="u1", payload={"nama_persona": "Nama Asli"})
    assert exc.value.status_code == 400
