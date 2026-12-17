from fastapi import APIRouter, Depends, File, UploadFile

from app.core.ratelimit import limit as rate_limit
from app.core.security import CurrentUser, get_current_user
from app.services import storage_service

router = APIRouter(prefix="/storage", tags=["storage"])

# Baca bertahap 64 KB: isi file tidak pernah ditampung sebagai satu objek bytes
# sebelum ukurannya dipastikan di bawah batas bucket.
_CHUNK_BYTES = 64 * 1024


async def _read_within_limit(file: UploadFile, max_bytes: int) -> bytes:
    declared = getattr(file, "size", None)
    if declared is not None and declared > max_bytes:
        raise storage_service.too_large(max_bytes)

    buffer = bytearray()
    while True:
        chunk = await file.read(_CHUNK_BYTES)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise storage_service.too_large(max_bytes)
    return bytes(buffer)


@router.post("/upload/{bucket}", dependencies=[Depends(rate_limit("storage:upload", 30, 3600))])
async def upload_file(
    bucket: str,
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(get_current_user),
) -> dict:
    rules = storage_service.bucket_rules(bucket)
    content = await _read_within_limit(file, rules["max_bytes"])
    url = storage_service.upload_file(
        bucket=bucket,
        user_id=current_user.id,
        content=content,
        content_type=file.content_type or "application/octet-stream",
    )
    return {"url": url}
