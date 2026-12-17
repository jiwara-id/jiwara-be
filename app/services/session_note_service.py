"""Catatan sesi privat psikolog.

RLS `session_notes` hanya membuka select/insert/update untuk psikolog pemilik
appointment. Service ini menambah guard aplikatif supaya pesan error jelas dan
catatan tidak bisa ditulis untuk sesi yang belum dikonfirmasi.
"""

from supabase import Client

from app.core.errors import bad_request, forbidden, not_found, run

_EDITABLE_STATUSES = {"CONFIRMED", "COMPLETED"}

def _own_psychologist(client: Client, user_id: str) -> dict:
    own = run(
        client.table("psychologists")
        .select("id_psychologist")
        .eq("id_user", user_id)
        .maybe_single()
    ).data
    if not own:
        raise forbidden("Hanya psikolog yang dapat menulis catatan sesi")
    return own

def upsert_note(client: Client, user_id: str, appointment_id: str, catatan: str) -> dict:
    own = _own_psychologist(client, user_id)

    appointment = run(
        client.table("psychologist_appointments")
        .select("id_appointment, id_psychologist, status")
        .eq("id_appointment", appointment_id)
        .maybe_single()
    ).data
    if not appointment:
        raise not_found("Janji temu tidak ditemukan")
    if appointment["id_psychologist"] != own["id_psychologist"]:
        raise forbidden("Catatan ini bukan milik sesimu")
    if appointment["status"] not in _EDITABLE_STATUSES:
        raise bad_request("Catatan sesi hanya bisa ditulis untuk sesi yang dikonfirmasi atau selesai")

    cleaned = (catatan or "").strip()
    if not cleaned:
        raise bad_request("Catatan sesi tidak boleh kosong")

    body = {
        "id_appointment": appointment_id,
        "id_psychologist": own["id_psychologist"],
        "catatan": cleaned,
    }
    result = run(
        client.table("session_notes")
        .upsert(body, on_conflict="id_appointment")
        .select("*")
    )
    if not result.data:
        raise not_found("Janji temu tidak ditemukan")
    return result.data[0]
