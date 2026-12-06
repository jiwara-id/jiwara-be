from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.schemas.event import SessionType

EventProposalStatus = Literal[
    "DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "CANCELLED"
]


def _http_url(value: str | None) -> str | None:
    if value and not value.lower().startswith(("https://", "http://")):
        raise ValueError("Harus berupa tautan http(s)")
    return value or None


class EventProposalCreate(BaseModel):
    judul: str = Field(min_length=3, max_length=200)
    penyelenggara: str = Field(min_length=2, max_length=150)
    penyelenggara_info: str | None = Field(default=None, max_length=200)
    deskripsi: str | None = Field(default=None, max_length=5000)
    gambar_url: str | None = Field(default=None, max_length=500)
    tanggal_mulai: datetime
    tanggal_selesai: datetime
    lokasi: str | None = Field(default=None, max_length=500)
    type: SessionType
    link_meeting: str | None = Field(default=None, max_length=500)
    harga: Decimal = Field(default=Decimal("0"), ge=0, le=Decimal("100000000"))
    kapasitas: int | None = Field(default=None, gt=0, le=100000)
    batas_pendaftaran: datetime | None = None
    kontak_email: EmailStr | None = None
    kontak_telepon: str | None = Field(default=None, max_length=30)

    _check_urls = field_validator("gambar_url", "link_meeting")(_http_url)


class EventProposalUpdate(BaseModel):
    judul: str | None = Field(default=None, min_length=3, max_length=200)
    penyelenggara: str | None = Field(default=None, min_length=2, max_length=150)
    penyelenggara_info: str | None = Field(default=None, max_length=200)
    deskripsi: str | None = Field(default=None, max_length=5000)
    gambar_url: str | None = Field(default=None, max_length=500)
    tanggal_mulai: datetime | None = None
    tanggal_selesai: datetime | None = None
    lokasi: str | None = Field(default=None, max_length=500)
    type: SessionType | None = None
    link_meeting: str | None = Field(default=None, max_length=500)
    harga: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    kapasitas: int | None = Field(default=None, gt=0, le=100000)
    batas_pendaftaran: datetime | None = None
    kontak_email: EmailStr | None = None
    kontak_telepon: str | None = Field(default=None, max_length=30)

    _check_urls = field_validator("gambar_url", "link_meeting")(_http_url)


class EventProposalOut(BaseModel):
    id_proposal: str
    id_user: str
    judul: str
    penyelenggara: str
    penyelenggara_info: str | None = None
    deskripsi: str | None = None
    gambar_url: str | None = None
    tanggal_mulai: datetime
    tanggal_selesai: datetime
    batas_pendaftaran: datetime | None = None
    lokasi: str | None = None
    type: SessionType
    link_meeting: str | None = None
    harga: Decimal
    kapasitas: int | None = None
    kontak_email: str | None = None
    kontak_telepon: str | None = None
    status: EventProposalStatus
    catatan_admin: str | None = None
    id_event: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class EventProposalReview(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    catatan: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _require_reason_on_reject(self) -> "EventProposalReview":
        if self.status == "REJECTED" and not (self.catatan or "").strip():
            raise ValueError("Catatan penolakan wajib diisi")
        return self
