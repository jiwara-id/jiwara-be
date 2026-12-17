from datetime import datetime

from pydantic import BaseModel, Field

class SessionNoteIn(BaseModel):
    catatan: str = Field(min_length=1, max_length=5000)

class SessionNoteOut(BaseModel):
    id_note: str
    id_appointment: str
    id_psychologist: str
    catatan: str
    created_at: datetime
    updated_at: datetime
