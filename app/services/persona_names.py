"""Nama persona anonim: generator dan validasi pola.

Daftar kata di sini harus sama dengan `PERSONA_WORDS` di
`jiwara-fe/src/service/forumService.js`. Nama hanya boleh hasil generator
(`<frasa> #<dua digit>`) supaya user tidak bisa memakai nama asli atau menyamar
sebagai pihak lain lewat API langsung.
"""

import random
import re

from app.core.errors import bad_request

WORDS: tuple[str, ...] = (
    "Daun Teduh",
    "Tunas Harapan",
    "Awan Putih",
    "Pelangi Senja",
    "Embun Pagi",
    "Surya Hangat",
    "Bintang Malam",
    "Cahaya Damai",
    "Ombak Tenang",
    "Angin Sepoi",
    "Bulan Sabit",
    "Kabut Lembut",
    "Hujan Rintik",
    "Pohon Rindang",
    "Senja Jingga",
)

_PATTERN = re.compile(rf"^(?:{'|'.join(re.escape(word) for word in WORDS)}) #\d{{2}}$")


def generate() -> str:
    return f"{random.choice(WORDS)} #{random.randint(0, 99):02d}"


def is_valid(name: str | None) -> bool:
    return bool(_PATTERN.match((name or "").strip()))


def ensure_valid(name: str | None) -> str:
    """Kembalikan nama yang sudah dirapikan, atau 400 kalau bukan hasil generator."""
    cleaned = (name or "").strip()
    if not _PATTERN.match(cleaned):
        raise bad_request(
            "Nama anonim dibuat otomatis. Gunakan tombol Acak, jangan menulis nama sendiri."
        )
    return cleaned
