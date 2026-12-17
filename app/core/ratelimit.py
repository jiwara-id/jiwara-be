"""Rate limit sederhana (sliding window) tanpa dependensi tambahan.

Penyimpanan ada di memori proses, jadi hitungan berlaku per instance. Di Vercel
serverless beberapa instance bisa jalan bersamaan: angka di sini adalah batas per
instance, bukan kuota global. Dipilih supaya tidak perlu Redis atau tabel baru.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

# Batas jumlah kunci yang disimpan; kalau lewat, cache dibersihkan. Memori
# terlindungi, hitungan bisa reset sesekali (rate limit, bukan audit).
_MAX_KEYS = 20_000
_LOCK = threading.Lock()
_BUCKETS: dict[str, deque[float]] = {}


def client_ip(request: Request) -> str:
    """IP klien dari header proxy (Vercel) atau koneksi langsung."""
    for header in ("x-real-ip", "x-vercel-forwarded-for", "x-forwarded-for"):
        value = request.headers.get(header)
        if value:
            return value.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _consume(key: str, max_hits: int, window_seconds: float) -> int:
    """Catat satu hit. Kembalikan 0 kalau lolos, atau detik tunggu kalau kena batas."""
    now = time.monotonic()
    cutoff = now - window_seconds
    with _LOCK:
        bucket = _BUCKETS.get(key)
        if bucket is None:
            if len(_BUCKETS) >= _MAX_KEYS:
                _BUCKETS.clear()
            bucket = deque()
            _BUCKETS[key] = bucket
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= max_hits:
            return max(1, int(bucket[0] + window_seconds - now) + 1)
        bucket.append(now)
        return 0


def limit(scope: str, max_hits: int, window_seconds: int):
    """Dependency FastAPI: batasi `max_hits` request per IP dalam `window_seconds`."""

    def dependency(request: Request) -> None:
        retry_after = _consume(f"{scope}:{client_ip(request)}", max_hits, window_seconds)
        if retry_after:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Terlalu banyak permintaan. Coba lagi sebentar lagi.",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency


def reset() -> None:
    """Kosongkan hitungan (dipakai test)."""
    with _LOCK:
        _BUCKETS.clear()
