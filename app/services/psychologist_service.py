import logging
from datetime import date, datetime, time, timedelta, timezone

from fastapi import HTTPException
from supabase import Client

from app.core.errors import bad_request, forbidden, not_found, run
from app.core.supabase_client import get_service_client
from app.core.timezone import WIB, wib_day_bounds
from app.schemas.psychologist import AppointmentCreate
from app.services import chat_service, notification_service, payment_service


# --- psychologists ---------------------------------------------------------

_PUBLIC_SELECT = "*, psychologist_schedules(*)"


def _with_active_schedules(row: dict) -> dict:
    schedules = row.pop("psychologist_schedules", None) or []
    row["jadwal"] = sorted(
        (s for s in schedules if s.get("is_active")),
        key=lambda s: (s["hari"], s["jam_mulai"]),
    )
    return row


def list_psychologists(
    client: Client, kota: str | None, spesialisasi: str | None, limit: int, offset: int
) -> list[dict]:
    # Hanya psikolog yang sudah dipublikasikan: diverifikasi admin dan status ACTIVE.
    query = (
        client.table("psychologists")
        .select(_PUBLIC_SELECT)
        .eq("verification_status", "VERIFIED")
        .eq("status", "ACTIVE")
        .order("nama_profesional")
    )
    if kota:
        query = query.ilike("kota", kota)
    if spesialisasi:
        query = query.ilike("spesialisasi", f"%{spesialisasi}%")
    rows = run(query.range(offset, offset + limit - 1)).data
    return [_with_active_schedules(row) for row in rows]


def get_psychologist(client: Client, psychologist_id: str) -> dict:
    result = run(
        client.table("psychologists")
        .select(_PUBLIC_SELECT)
        .eq("id_psychologist", psychologist_id)
        .maybe_single()
    )
    if not result.data:
        raise not_found("Psikolog tidak ditemukan")
    return _with_active_schedules(result.data)


def _find_own_psychologist(client: Client, user_id: str) -> dict | None:
    result = run(
        client.table("psychologists").select("*").eq("id_user", user_id).maybe_single()
    )
    return result.data


def get_own_psychologist(client: Client, user_id: str) -> dict:
    row = _find_own_psychologist(client, user_id)
    if not row:
        raise not_found("Kamu belum terdaftar sebagai psikolog")
    return row


# Field yang wajib lengkap sebelum pengajuan boleh dikirim.
_ONBOARDING_REQUIRED_FIELDS = (
    "nama_profesional",
    "spesialisasi",
    "kota",
    "nomor_himpsi",
    "nomor_sipp",
    "dokumen_verifikasi_url",
)

_PROFILE_FIELDS = {"nama_profesional", "spesialisasi", "kota"}


def _missing_onboarding_fields(row: dict) -> list[str]:
    missing: list[str] = []
    for field in _ONBOARDING_REQUIRED_FIELDS:
        value = row.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            missing.append(field)
    return missing


def _has_active_schedule(client: Client, psychologist_id: str) -> bool:
    result = run(
        client.table("psychologist_schedules")
        .select("id_schedule")
        .eq("id_psychologist", psychologist_id)
        .eq("is_active", True)
        .limit(1)
    )
    return bool(result.data)


def _onboarding_next_step(
    status: str, missing: list[str], has_schedule: bool
) -> str:
    if status == "VERIFIED":
        return "done"
    if status == "PENDING":
        return "waiting"
    if missing:
        return "profile" if any(f in _PROFILE_FIELDS for f in missing) else "documents"
    if not has_schedule:
        return "schedule"
    return "submit"


def get_onboarding_status(client: Client, user_id: str) -> dict:
    row = _find_own_psychologist(client, user_id)
    if not row:
        return {
            "status": "NOT_STARTED",
            "registered": False,
            "can_submit": False,
            "missing_fields": list(_ONBOARDING_REQUIRED_FIELDS),
            "has_active_schedule": False,
            "submitted_at": None,
            "verified_at": None,
            "catatan_verifikasi": None,
            "next_step": "profile",
        }

    missing = _missing_onboarding_fields(row)
    has_schedule = _has_active_schedule(client, row["id_psychologist"])
    status = row["verification_status"]
    can_submit = status in ("DRAFT", "REJECTED") and not missing and has_schedule
    return {
        "status": status,
        "registered": True,
        "can_submit": can_submit,
        "missing_fields": missing,
        "has_active_schedule": has_schedule,
        "submitted_at": row.get("submitted_at"),
        "verified_at": row.get("verified_at"),
        "catatan_verifikasi": row.get("catatan_verifikasi"),
        "next_step": _onboarding_next_step(status, missing, has_schedule),
    }


def submit_application(client: Client, user_id: str) -> dict:
    row = _find_own_psychologist(client, user_id)
    if not row:
        raise not_found("Kamu belum memulai pendaftaran psikolog")
    if row["verification_status"] not in ("DRAFT", "REJECTED"):
        raise bad_request("Pengajuan ini tidak dapat dikirim ulang")

    missing = _missing_onboarding_fields(row)
    if missing:
        raise bad_request("Lengkapi data berikut sebelum submit: " + ", ".join(missing))
    if not _has_active_schedule(client, row["id_psychologist"]):
        raise bad_request("Tambahkan minimal satu jadwal praktik aktif sebelum submit")

    result = run(
        get_service_client()
        .table("psychologists")
        .update(
            {
                "verification_status": "PENDING",
                "submitted_at": datetime.now(timezone.utc).isoformat(),
                "catatan_verifikasi": None,
            }
        )
        .eq("id_psychologist", row["id_psychologist"])
        .in_("verification_status", ["DRAFT", "REJECTED"])
        .select("id_psychologist")
    )
    if not result.data:
        raise HTTPException(409, "Status pengajuan berubah. Muat ulang lalu coba lagi.")

    return get_onboarding_status(client, user_id)


def register_psychologist(client: Client, user_id: str, payload: dict) -> dict:
    body = {**payload, "id_user": user_id}
    return run(client.table("psychologists").insert(body).select("*")).data[0]


def update_own_psychologist(client: Client, user_id: str, payload: dict) -> dict:
    if not payload:
        return get_own_psychologist(client, user_id)
    result = run(
        client.table("psychologists").update(payload).eq("id_user", user_id).select("*")
    )
    if not result.data:
        raise not_found("Kamu belum terdaftar sebagai psikolog")
    return result.data[0]


def list_for_admin(
    client: Client, verification_status: str | None, limit: int, offset: int
) -> list[dict]:
    # RLS mengizinkan admin melihat semua psikolog (termasuk PENDING/REJECTED).
    query = client.table("psychologists").select("*").order("updated_at", desc=True)
    if verification_status:
        query = query.eq("verification_status", verification_status)
    return run(query.range(offset, offset + limit - 1)).data


def set_verification(
    client: Client, psychologist_id: str, verification_status: str, catatan: str | None
) -> dict:
    is_verified = verification_status == "VERIFIED"
    catatan_verifikasi = catatan.strip() if verification_status == "REJECTED" and catatan else None
    body = {
        "verification_status": verification_status,
        "catatan_verifikasi": catatan_verifikasi,
        "verified_at": datetime.now(timezone.utc).isoformat() if is_verified else None,
    }
    result = run(
        client.table("psychologists")
        .update(body)
        .eq("id_psychologist", psychologist_id)
        .select("*")
    )
    if not result.data:
        raise not_found("Psikolog tidak ditemukan")

    row = result.data[0]
    title = "Verifikasi psikolog disetujui" if is_verified else "Verifikasi psikolog ditolak"
    message = (
        "Pengajuan profil psikolog kamu telah disetujui."
        if is_verified
        else f"Pengajuan profil psikolog kamu ditolak. Catatan admin: {catatan_verifikasi}"
    )
    try:
        notification_service.create_notification(
            get_service_client(),
            row["id_user"],
            "PSYCHOLOGIST_VERIFICATION",
            title,
            message,
            row["id_psychologist"],
        )
    except Exception:
        logging.getLogger(__name__).warning(
            "Gagal mengirim notifikasi verifikasi psikolog %s", psychologist_id, exc_info=True
        )
    return row


# --- schedules ---------------------------------------------------------

def list_schedules(client: Client, psychologist_id: str, active_only: bool) -> list[dict]:
    query = (
        client.table("psychologist_schedules")
        .select("*")
        .eq("id_psychologist", psychologist_id)
        .order("hari")
    )
    if active_only:
        query = query.eq("is_active", True)
    return run(query).data


def create_schedule(client: Client, psychologist_id: str, payload: dict) -> dict:
    body = {**payload, "id_psychologist": psychologist_id}
    try:
        return run(client.table("psychologist_schedules").insert(body).select("*")).data[0]
    except HTTPException as exc:
        if exc.status_code == 409:
            raise HTTPException(
                409, "Jadwal praktik tumpang tindih dengan jadwal lain pada hari yang sama"
            ) from exc
        raise


def update_schedule(
    client: Client, psychologist_id: str, schedule_id: str, payload: dict
) -> dict:
    try:
        result = run(
            client.table("psychologist_schedules")
            .update(payload)
            .eq("id_schedule", schedule_id)
            .eq("id_psychologist", psychologist_id)
            .select("*")
        )
    except HTTPException as exc:
        if exc.status_code == 409:
            raise HTTPException(
                409, "Jadwal praktik tumpang tindih dengan jadwal lain pada hari yang sama"
            ) from exc
        raise
    if not result.data:
        raise not_found("Jadwal tidak ditemukan")
    return result.data[0]


def delete_schedule(client: Client, psychologist_id: str, schedule_id: str) -> None:
    result = run(
        client.table("psychologist_schedules")
        .delete()
        .eq("id_schedule", schedule_id)
        .eq("id_psychologist", psychologist_id)
        .select("id_schedule")
    )
    if not result.data:
        raise not_found("Jadwal tidak ditemukan")


# --- appointments ---------------------------------------------------------

# Jadwal praktik disimpan sebagai jam lokal tanpa zona waktu; diasumsikan WIB.
MAX_SESSION = timedelta(hours=3)
ACTIVE_APPOINTMENT_STATUSES = ("PENDING", "CONFIRMED")


def _ensure_no_appointment_overlap(
    psychologist_id: str, start: datetime, end: datetime
) -> None:
    """Pre-check bentrok sebelum insert. Constraint DB tetap jadi pengaman race."""
    result = run(
        get_service_client()
        .table("psychologist_appointments")
        .select("id_appointment")
        .eq("id_psychologist", psychologist_id)
        .in_("status", list(ACTIVE_APPOINTMENT_STATUSES))
        .lt("tanggal_mulai", end.isoformat())
        .gt("tanggal_selesai", start.isoformat())
        .limit(1)
    )
    if result.data:
        raise HTTPException(409, "Jadwal ini sudah dipesan. Silakan pilih jam lain.")

_APPOINTMENT_SELECT = (
    "*, psikolog:psychologists(nama_profesional, kota, alamat_praktik, tarif_sesi), "
    "klien:profiles(nama_lengkap, username), "
    "tagihan:payments(id_payment, status, total, expired_at, created_at)"
)

# Transisi status yang diizinkan per peran.
_CLIENT_TRANSITIONS = {"PENDING": {"CANCELLED"}, "CONFIRMED": {"CANCELLED"}}
_PSYCHOLOGIST_TRANSITIONS = {
    "PENDING": {"CONFIRMED", "CANCELLED"},
    "CONFIRMED": {"COMPLETED", "CANCELLED"},
}


def _with_payment(row: dict) -> dict:
    tagihan = sorted(row.pop("tagihan", None) or [], key=lambda p: p["created_at"], reverse=True)
    latest = tagihan[0] if tagihan else None
    row["pembayaran"] = latest
    row["tarif_sesi"] = (row.get("psikolog") or {}).get("tarif_sesi") or 0
    row["perlu_bayar"] = (
        row["status"] == "PENDING"
        and float(row["tarif_sesi"]) > 0
        and not any(p["status"] == "PAID" for p in tagihan)
    )
    return row


def _with_session_notes(client: Client, rows: list[dict]) -> list[dict]:
    """Tempel catatan sesi privat. RLS mengembalikan kosong untuk klien."""
    if not rows:
        return rows
    ids = [row["id_appointment"] for row in rows]
    notes = run(
        client.table("session_notes").select("*").in_("id_appointment", ids)
    ).data or []
    by_appointment = {note["id_appointment"]: note for note in notes}
    for row in rows:
        row["catatan_sesi"] = by_appointment.get(row["id_appointment"])
    return rows


def _get_appointment_row(client: Client, appointment_id: str) -> dict:
    result = run(
        client.table("psychologist_appointments")
        .select(_APPOINTMENT_SELECT)
        .eq("id_appointment", appointment_id)
        .maybe_single()
    )
    if not result.data:
        raise not_found("Janji temu tidak ditemukan")
    row = _with_payment(result.data)
    return _with_session_notes(client, [row])[0]


def list_appointments_for_user(client: Client, limit: int, offset: int) -> list[dict]:
    # Tutup dulu tagihan yang lewat batas supaya status janji temu sudah terbaru.
    payment_service.expire_stale_payments()
    # RLS: user melihat janji temu miliknya; psikolog melihat janji temu kliennya.
    result = run(
        client.table("psychologist_appointments")
        .select(_APPOINTMENT_SELECT)
        .order("tanggal_mulai", desc=True)
        .range(offset, offset + limit - 1)
    )
    return _with_session_notes(client, [_with_payment(row) for row in result.data])


def get_appointment(client: Client, appointment_id: str) -> dict:
    payment_service.expire_stale_payments()
    return _get_appointment_row(client, appointment_id)


def list_busy_slots(psychologist_id: str, tanggal: date) -> list[dict]:
    """Rentang waktu yang sudah terisi pada satu hari (WIB), tanpa data pemesan.

    Pakai service client karena RLS menyembunyikan janji temu user lain,
    padahal pemesan perlu tahu jam mana yang sudah terisi.
    """
    day_start, day_end = wib_day_bounds(tanggal)
    result = run(
        get_service_client()
        .table("psychologist_appointments")
        .select("tanggal_mulai, tanggal_selesai")
        .eq("id_psychologist", psychologist_id)
        .in_("status", list(ACTIVE_APPOINTMENT_STATUSES))
        .lt("tanggal_mulai", day_end)
        .gt("tanggal_selesai", day_start)
        .order("tanggal_mulai")
    )
    return result.data


def _ensure_within_schedule(client: Client, psychologist_id: str, start: datetime, end: datetime) -> None:
    start_local, end_local = start.astimezone(WIB), end.astimezone(WIB)
    if start_local.date() != end_local.date():
        raise bad_request("Sesi harus dimulai dan selesai di hari yang sama")

    schedules = list_schedules(client, psychologist_id, active_only=True)
    hari = start_local.isoweekday()  # 1 = Senin ... 7 = Minggu
    for s in schedules:
        if s["hari"] != hari:
            continue
        jam_mulai = time.fromisoformat(s["jam_mulai"])
        jam_selesai = time.fromisoformat(s["jam_selesai"])
        if jam_mulai <= start_local.time() and end_local.time() <= jam_selesai:
            return
    raise bad_request("Waktu yang dipilih di luar jadwal praktik psikolog")


def create_appointment(client: Client, user_id: str, payload: AppointmentCreate) -> dict:
    # get_psychologist lewat client user: RLS hanya mengembalikan psikolog VERIFIED (atau milik sendiri).
    psychologist = get_psychologist(client, payload.id_psychologist)
    if psychologist["verification_status"] != "VERIFIED" or psychologist["status"] != "ACTIVE":
        raise bad_request("Psikolog ini sedang tidak menerima janji temu")
    if psychologist["id_user"] == user_id:
        raise bad_request("Tidak dapat membuat janji temu dengan diri sendiri")

    start, end = payload.tanggal_mulai, payload.tanggal_selesai
    if start.tzinfo is None or end.tzinfo is None:
        raise bad_request("Waktu harus menyertakan zona waktu")
    if end <= start:
        raise bad_request("Waktu selesai harus setelah waktu mulai")
    if end - start > MAX_SESSION:
        raise bad_request("Durasi sesi maksimal 3 jam")
    if start <= datetime.now(timezone.utc):
        raise bad_request("Waktu sesi sudah lewat, pilih waktu lain")
    _ensure_within_schedule(client, payload.id_psychologist, start, end)
    _ensure_no_appointment_overlap(payload.id_psychologist, start, end)

    if payload.type == "OFFLINE":
        if not psychologist.get("alamat_praktik"):
            raise bad_request("Psikolog ini belum menyediakan sesi tatap muka")
        lokasi = ", ".join(filter(None, [psychologist["alamat_praktik"], psychologist.get("kota")]))
    else:
        lokasi = "Sesi online — tautan dikirim psikolog setelah dikonfirmasi"

    body = {
        "id_user": user_id,
        "id_psychologist": payload.id_psychologist,
        "tanggal_mulai": start.isoformat(),
        "tanggal_selesai": end.isoformat(),
        "type": payload.type,
        "lokasi": lokasi,
        "catatan": (payload.catatan or "").strip() or None,
    }
    try:
        created = run(client.table("psychologist_appointments").insert(body).select("id_appointment")).data[0]
    except HTTPException as exc:
        if exc.status_code == 409:
            raise HTTPException(409, "Jam ini sudah dipesan. Silakan pilih jam lain.") from exc
        raise
    return _get_appointment_row(client, created["id_appointment"])


def update_appointment(client: Client, user_id: str, appointment_id: str, payload: dict) -> dict:
    appointment = _get_appointment_row(client, appointment_id)
    is_client = appointment["id_user"] == user_id
    own = run(
        client.table("psychologists").select("id_psychologist").eq("id_user", user_id).maybe_single()
    ).data
    is_psychologist = bool(own) and own["id_psychologist"] == appointment["id_psychologist"]

    body: dict = {}

    new_status = payload.get("status")
    if new_status and new_status != appointment["status"]:
        allowed = set()
        if is_client:
            allowed |= _CLIENT_TRANSITIONS.get(appointment["status"], set())
        if is_psychologist:
            allowed |= _PSYCHOLOGIST_TRANSITIONS.get(appointment["status"], set())
        if new_status not in allowed:
            raise forbidden("Perubahan status janji temu ini tidak diizinkan")
        if new_status == "CONFIRMED" and appointment["perlu_bayar"]:
            raise bad_request("Klien belum menyelesaikan pembayaran, sesi belum bisa dikonfirmasi")
        body["status"] = new_status

    if "catatan" in payload:
        if not is_client or appointment["status"] != "PENDING":
            raise forbidden("Catatan hanya bisa diubah pemesan selama menunggu konfirmasi")
        body["catatan"] = payload["catatan"]

    if "lokasi" in payload:
        if not is_psychologist:
            raise forbidden("Hanya psikolog yang dapat mengubah lokasi / tautan sesi")
        body["lokasi"] = payload["lokasi"]

    if not body:
        return appointment

    run(
        client.table("psychologist_appointments")
        .update(body)
        .eq("id_appointment", appointment_id)
    )

    # Setelah dikonfirmasi, buka ruang percakapan user <-> psikolog.
    if body.get("status") == "CONFIRMED":
        try:
            chat_service.ensure_conversation_for_appointment(appointment)
        except Exception:
            logging.getLogger(__name__).warning(
                "Gagal membuat percakapan untuk appointment %s", appointment_id, exc_info=True
            )

    return _get_appointment_row(client, appointment_id)
