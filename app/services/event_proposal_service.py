from supabase import Client

from app.core.errors import bad_request, not_found, run
from app.services import event_service

_EDITABLE_STATUSES = ("DRAFT", "REJECTED")
_CANCELLABLE_STATUSES = ("DRAFT", "SUBMITTED", "REJECTED")


def _validate(payload: dict) -> None:
    event_service.validate_event_schedule(payload, is_new=True)


def _get_own_proposal(client: Client, proposal_id: str) -> dict:
    result = run(
        client.table("event_proposals")
        .select("*")
        .eq("id_proposal", proposal_id)
        .maybe_single()
    )
    if not result.data:
        raise not_found("Proposal event tidak ditemukan")
    return result.data


# --- user --------------------------------------------------------------------


def create_proposal(client: Client, user_id: str, payload: dict) -> dict:
    body = {**payload, "id_user": user_id}
    _validate(body)
    return run(client.table("event_proposals").insert(body).select("*")).data[0]


def list_my_proposals(
    client: Client, user_id: str, status_filter: str | None, limit: int, offset: int
) -> list[dict]:
    query = (
        client.table("event_proposals")
        .select("*")
        .eq("id_user", user_id)
        .order("created_at", desc=True)
    )
    if status_filter:
        query = query.eq("status", status_filter)
    return run(query.range(offset, offset + limit - 1)).data


def get_my_proposal(client: Client, proposal_id: str) -> dict:
    return _get_own_proposal(client, proposal_id)


def update_proposal(client: Client, proposal_id: str, payload: dict) -> dict:
    row = _get_own_proposal(client, proposal_id)
    if row["status"] not in _EDITABLE_STATUSES:
        raise bad_request("Proposal hanya bisa diubah saat DRAFT atau REJECTED")
    if not payload:
        return row

    merged = {**row, **payload}
    _validate(merged)
    result = run(
        client.table("event_proposals")
        .update(payload)
        .eq("id_proposal", proposal_id)
        .select("*")
    )
    if not result.data:
        raise not_found("Proposal event tidak ditemukan")
    return result.data[0]


def submit_proposal(client: Client, proposal_id: str) -> dict:
    row = _get_own_proposal(client, proposal_id)
    if row["status"] not in _EDITABLE_STATUSES:
        raise bad_request("Proposal ini tidak dapat dikirim ulang")

    _validate(row)
    result = run(
        client.table("event_proposals")
        .update({"status": "SUBMITTED"})
        .eq("id_proposal", proposal_id)
        .in_("status", list(_EDITABLE_STATUSES))
        .select("*")
    )
    if not result.data:
        raise bad_request("Status proposal berubah. Muat ulang lalu coba lagi.")
    return result.data[0]


def cancel_proposal(client: Client, proposal_id: str) -> dict:
    row = _get_own_proposal(client, proposal_id)
    if row["status"] not in _CANCELLABLE_STATUSES:
        raise bad_request("Proposal ini tidak dapat dibatalkan")

    result = run(
        client.table("event_proposals")
        .update({"status": "CANCELLED"})
        .eq("id_proposal", proposal_id)
        .in_("status", list(_CANCELLABLE_STATUSES))
        .select("*")
    )
    if not result.data:
        raise bad_request("Status proposal berubah. Muat ulang lalu coba lagi.")
    return result.data[0]


# --- admin (service client) --------------------------------------------------


def admin_list_proposals(
    service: Client, status_filter: str | None, limit: int, offset: int
) -> list[dict]:
    query = (
        service.table("event_proposals")
        .select("*")
        .order("created_at", desc=True)
    )
    if status_filter:
        query = query.eq("status", status_filter)
    return run(query.range(offset, offset + limit - 1)).data


def admin_get_proposal(service: Client, proposal_id: str) -> dict:
    result = run(
        service.table("event_proposals")
        .select("*")
        .eq("id_proposal", proposal_id)
        .maybe_single()
    )
    if not result.data:
        raise not_found("Proposal event tidak ditemukan")
    return result.data


def admin_review_proposal(
    service: Client, proposal_id: str, status_value: str, catatan: str | None
) -> dict:
    result = run(
        service.rpc(
            "review_event_proposal",
            {
                "p_id_proposal": proposal_id,
                "p_status": status_value,
                "p_catatan": catatan,
            },
        )
    )
    data = result.data
    if isinstance(data, list):
        data = data[0] if data else None
    if not data:
        raise not_found("Proposal event tidak ditemukan")
    return data
