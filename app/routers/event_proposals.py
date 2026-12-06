from fastapi import APIRouter, Depends, Query, status
from supabase import Client

from app.core.security import CurrentUser, get_current_user, get_scoped_client
from app.schemas.event_proposal import (
    EventProposalCreate,
    EventProposalOut,
    EventProposalStatus,
    EventProposalUpdate,
)
from app.services import event_proposal_service

router = APIRouter(prefix="/event-proposals", tags=["event-proposals"])


@router.post("", response_model=EventProposalOut, status_code=status.HTTP_201_CREATED)
def create_event_proposal(
    payload: EventProposalCreate,
    current_user: CurrentUser = Depends(get_current_user),
    client: Client = Depends(get_scoped_client),
) -> EventProposalOut:
    return event_proposal_service.create_proposal(
        client, current_user.id, payload.model_dump(mode="json")
    )


@router.get("/me", response_model=list[EventProposalOut])
def list_my_event_proposals(
    status_filter: EventProposalStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: CurrentUser = Depends(get_current_user),
    client: Client = Depends(get_scoped_client),
) -> list[EventProposalOut]:
    return event_proposal_service.list_my_proposals(
        client, current_user.id, status_filter, limit, offset
    )


@router.get("/{proposal_id}", response_model=EventProposalOut)
def get_my_event_proposal(
    proposal_id: str, client: Client = Depends(get_scoped_client)
) -> EventProposalOut:
    return event_proposal_service.get_my_proposal(client, proposal_id)


@router.patch("/{proposal_id}", response_model=EventProposalOut)
def update_my_event_proposal(
    proposal_id: str,
    payload: EventProposalUpdate,
    client: Client = Depends(get_scoped_client),
) -> EventProposalOut:
    body = payload.model_dump(mode="json", exclude_unset=True)
    return event_proposal_service.update_proposal(client, proposal_id, body)


@router.post("/{proposal_id}/submit", response_model=EventProposalOut)
def submit_my_event_proposal(
    proposal_id: str, client: Client = Depends(get_scoped_client)
) -> EventProposalOut:
    return event_proposal_service.submit_proposal(client, proposal_id)


@router.post("/{proposal_id}/cancel", response_model=EventProposalOut)
def cancel_my_event_proposal(
    proposal_id: str, client: Client = Depends(get_scoped_client)
) -> EventProposalOut:
    return event_proposal_service.cancel_proposal(client, proposal_id)
