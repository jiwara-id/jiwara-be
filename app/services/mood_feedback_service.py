import json
import logging
from datetime import datetime

import httpx
from fastapi import HTTPException, status
from supabase import Client

from app.core.config import get_settings
from app.core.errors import bad_request, not_found, run
from app.core.timezone import today_wib, wib_day_bounds

# Alur: check-in mood (POST /wellness/moods) tetap murni menyimpan data. Feedback
# dibuat lewat endpoint terpisah, satu kali per mood entry, lalu di-cache di tabel
# mood_feedback supaya Gemini tidak dipanggil ulang tiap halaman dibuka.

logger = logging.getLogger(__name__)

GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

CARE_MOODS = ("Cemas", "Sedih")
CRISIS_KEYWORDS = (
    "bunuh diri",
    "bundir",
    "mengakhiri hidup",
    "akhiri hidup",
    "ingin mati",
    "pengen mati",
    "pengin mati",
    "tidak ingin hidup",
    "ga mau hidup",
    "gak mau hidup",
    "menyakiti diri",
    "melukai diri",
    "self harm",
    "self-harm",
    "overdosis",
    "putus asa",
    "tidak berharga",
)

# Frasa yang tidak boleh muncul di keluaran AI. Kalau muncul, hasil dianggap
# tidak aman dan diganti template lokal. Istilah diagnosis memakai frasa utuh:
# kata "gangguan" sendiri juga wajar ("tanpa gangguan layar").
DIAGNOSIS_TERMS = (
    "depresi",
    "depression",
    "kamu bipolar",
    "kamu skizofrenia",
    "kamu mengalami gangguan",
    "kamu punya gangguan",
    "kamu menderita",
    "kamu didiagnosis",
    "diagnosis",
    "diagnosa",
    "gangguan jiwa",
    "gangguan mental",
    "gangguan kecemasan",
    "gangguan suasana hati",
    "gangguan mood",
    "antidepresan",
    "antipsikotik",
    "obat",
    "dosis",
    "resep",
)

FACTOR_PREFIX = "Faktor: "

SYSTEM_PROMPT = """Kamu pendamping refleksi mood untuk aplikasi kesehatan mental Jiwara.
Aturan wajib:
- Balas dalam bahasa Indonesia yang hangat, tenang, dan tidak menghakimi.
- Jangan menegakkan diagnosis, jangan sebut nama gangguan, jangan bahas obat atau dosis.
- Jangan mengaku sebagai psikolog atau dokter, dan jangan menyebut dirimu AI.
- Jangan menyalin data mentah pengguna.
- "ringkasan": 2 sampai 3 kalimat, validasi perasaan dan normalisasi pengalaman.
- "saran": satu langkah kecil konkret yang bisa dilakukan hari ini, satu kalimat.
- "pertanyaan_refleksi": satu pertanyaan terbuka singkat.
- Jangan pakai tanda pisah panjang. Total maksimal 70 kata."""

CARE_PROMPT = """Kamu pendamping refleksi mood untuk aplikasi kesehatan mental Jiwara.
Pengguna mencatat mood yang menunjukkan tekanan berat hari ini. Aturan wajib:
- Balas dalam bahasa Indonesia yang hangat, tenang, dan tidak menghakimi.
- Jangan menegakkan diagnosis, jangan sebut nama gangguan, jangan bahas obat atau dosis.
- Jangan mengaku sebagai psikolog atau dokter, dan jangan menyebut dirimu AI.
- "ringkasan": akui bahwa hari ini berat dan mencatatnya sudah langkah berarti, 2 sampai 3 kalimat.
- "saran": ajak menghubungi psikolog di Jiwara atau layanan bantuan krisis hari ini, satu kalimat.
- "pertanyaan_refleksi": satu pertanyaan singkat tentang siapa yang bisa menemani hari ini.
- Jangan memberi saran teknis ringan seperti olahraga, jurnal, atau tidur.
- Jangan pakai tanda pisah panjang. Total maksimal 70 kata."""

FALLBACK: dict[str, dict[str, str]] = {
    "Sangat Baik": {
        "ringkasan": "Terima kasih sudah mencatat rasa senangmu hari ini. Momen seperti ini layak disadari, bukan hanya dilewati.",
        "saran": "Sebutkan satu hal yang membuat hari ini terasa baik, lalu simpan sebagai pengingat.",
        "pertanyaan_refleksi": "Apa yang ingin kamu ulangi dari hari ini?",
    },
    "Tenang": {
        "ringkasan": "Hari yang tenang juga layak dicatat. Ketenangan sering lewat tanpa kita sadari.",
        "saran": "Ambil satu menit untuk diam dan perhatikan napasmu.",
        "pertanyaan_refleksi": "Bagian mana dari hari ini yang paling menenangkan?",
    },
    "Biasa": {
        "ringkasan": "Hari biasa tetap berarti, dan mencatatnya membantu kamu mengenali ritme perasaanmu.",
        "saran": "Tulis satu hal kecil yang berjalan sesuai harapanmu hari ini.",
        "pertanyaan_refleksi": "Apa yang sebenarnya kamu butuhkan hari ini?",
    },
    "Sedih": {
        "ringkasan": "Sedih itu berat, dan kamu sudah memberi ruang untuknya dengan mencatat. Perasaan ini tidak harus kamu selesaikan sendirian.",
        "saran": "Ceritakan satu kalimat tentang harimu ke orang yang kamu percaya.",
        "pertanyaan_refleksi": "Apa yang paling ingin kamu dengar hari ini?",
    },
    "Cemas": {
        "ringkasan": "Rasa cemas bisa membuat pikiran bekerja terlalu keras. Menyadarinya adalah langkah pertama yang berarti.",
        "saran": "Tuliskan satu kekhawatiran yang paling kuat, lalu tandai bagian yang benar-benar bisa kamu kendalikan.",
        "pertanyaan_refleksi": "Hal apa yang berada di luar kendalimu dan boleh kamu lepaskan hari ini?",
    },
    "Lelah": {
        "ringkasan": "Lelah adalah tanda tubuh dan pikiranmu meminta jeda, bukan tanda lemah.",
        "saran": "Sisihkan sepuluh menit tanpa layar untuk beristirahat hari ini.",
        "pertanyaan_refleksi": "Apa yang paling menguras energimu akhir-akhir ini?",
    },
}

CARE_FALLBACK = {
    "ringkasan": "Yang kamu rasakan hari ini berat, dan kamu tidak harus melewatinya sendirian. Mencatatnya saja sudah langkah yang berarti.",
    "saran": "Hubungi psikolog di Jiwara atau layanan bantuan krisis hari ini, jangan tunggu sampai memburuk.",
    "pertanyaan_refleksi": "Siapa satu orang yang bisa menemanimu hari ini?",
}


def _note_factors(catatan: str | None) -> tuple[list[str], str]:
    if not catatan:
        return [], ""
    first, *rest = catatan.split("\n")
    if first.startswith(FACTOR_PREFIX):
        factors = [f.strip() for f in first[len(FACTOR_PREFIX):].split(",") if f.strip()]
        return factors, "\n".join(rest).strip()
    return [], catatan.strip()


def needs_care(entry: dict) -> bool:
    catatan = (entry.get("catatan") or "").lower()
    if any(k in catatan for k in CRISIS_KEYWORDS):
        return True
    return entry.get("mood") in CARE_MOODS and int(entry.get("intensitas") or 0) >= 4


def _contains_diagnosis(content: dict) -> bool:
    text = " ".join(str(content.get(k, "")) for k in ("ringkasan", "saran", "pertanyaan_refleksi")).lower()
    return any(term in text for term in DIAGNOSIS_TERMS)


def _clean_text(value, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    return text[:limit]


def _build_user_prompt(entry: dict) -> str:
    factors, note = _note_factors(entry.get("catatan"))
    lines = [
        "Check-in mood hari ini:",
        f"- Mood: {entry.get('mood')}",
        f"- Intensitas: {entry.get('intensitas')} dari 5",
        f"- Faktor pemicu: {', '.join(factors) if factors else 'tidak disebutkan'}",
        f"- Catatan: {note[:1000] if note else 'tidak ada'}",
    ]
    return "\n".join(lines)


def _strip_code_fence(text: str) -> str:
    if not text.startswith("```"):
        return text
    lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
    return "\n".join(lines).strip()


def _call_gemini(entry: dict, care: bool) -> dict | None:
    settings = get_settings()
    if not settings.gemini_api_key:
        return None

    payload = {
        "systemInstruction": {"parts": [{"text": CARE_PROMPT if care else SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": _build_user_prompt(entry)}]}],
        "generationConfig": {
            "temperature": 0.6,
            "maxOutputTokens": 1024,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "ringkasan": {"type": "STRING"},
                    "saran": {"type": "STRING"},
                    "pertanyaan_refleksi": {"type": "STRING"},
                },
                "required": ["ringkasan", "saran", "pertanyaan_refleksi"],
            },
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }

    try:
        response = httpx.post(
            GEMINI_ENDPOINT.format(model=settings.gemini_model),
            headers={"x-goog-api-key": settings.gemini_api_key},
            json=payload,
            timeout=settings.gemini_timeout_seconds,
        )
        if response.status_code != httpx.codes.OK:
            logger.warning("Gemini menolak permintaan feedback: %s %s", response.status_code, response.text[:300])
            return None
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Panggilan Gemini untuk feedback mood gagal: %s", exc)
        return None

    candidates = data.get("candidates") or []
    if not candidates:
        logger.warning("Gemini tidak mengembalikan kandidat feedback: %s", str(data)[:300])
        return None
    parts = (candidates[0].get("content") or {}).get("parts") or []
    raw = "".join(part.get("text", "") for part in parts).strip()
    if not raw:
        return None

    try:
        parsed = json.loads(_strip_code_fence(raw))
    except json.JSONDecodeError:
        logger.warning("Keluaran Gemini bukan JSON valid: %s", raw[:300])
        return None

    content = {
        "ringkasan": _clean_text(parsed.get("ringkasan"), 600),
        "saran": _clean_text(parsed.get("saran"), 300),
        "pertanyaan_refleksi": _clean_text(parsed.get("pertanyaan_refleksi"), 200),
    }
    if not content["ringkasan"] or not content["saran"]:
        return None
    if _contains_diagnosis(content):
        logger.warning("Keluaran Gemini memuat istilah diagnosis, memakai fallback")
        return None
    return content


def _fallback_content(entry: dict, care: bool) -> dict:
    if care:
        return dict(CARE_FALLBACK)
    return dict(FALLBACK.get(entry.get("mood"), FALLBACK["Biasa"]))


def _entry_for_user(client: Client, user_id: str, mood_id: str) -> dict:
    result = run(
        client.table("mood_entries")
        .select("id_mood_entry, id_user, mood, intensitas, catatan, created_at")
        .eq("id_user", user_id)
        .eq("id_mood_entry", mood_id)
        .maybe_single()
    )
    if not result.data:
        raise not_found("Catatan mood tidak ditemukan")
    return result.data


def _cached(client: Client, mood_id: str) -> dict | None:
    result = run(
        client.table("mood_feedback").select("*").eq("id_mood_entry", mood_id).maybe_single()
    )
    return result.data


def get_feedback(client: Client, user_id: str, mood_id: str) -> dict:
    _entry_for_user(client, user_id, mood_id)
    cached = _cached(client, mood_id)
    if not cached:
        raise not_found("Feedback untuk check-in ini belum tersedia")
    return cached


def generate_feedback(client: Client, user_id: str, mood_id: str) -> dict:
    entry = _entry_for_user(client, user_id, mood_id)

    lower, upper = wib_day_bounds(today_wib())
    created = datetime.fromisoformat(entry["created_at"])
    if not datetime.fromisoformat(lower) <= created < datetime.fromisoformat(upper):
        raise bad_request("Feedback hanya bisa diminta untuk check-in hari ini")

    cached = _cached(client, mood_id)
    if cached:
        return cached

    care = needs_care(entry)
    content = _call_gemini(entry, care)
    source = "ai"
    if content is None:
        content = _fallback_content(entry, care)
        source = "fallback"

    row = {
        "id_mood_entry": mood_id,
        **content,
        "mode": "care" if care else "normal",
        "source": source,
        "model": get_settings().gemini_model if source == "ai" else None,
    }

    try:
        created = run(client.table("mood_feedback").insert(row).select("*"))
        if created.data:
            return created.data[0]
    except HTTPException as exc:
        if exc.status_code != status.HTTP_409_CONFLICT:
            raise
        # Dua request bersamaan: baris sudah dibuat request lain, pakai yang ada.
        cached = _cached(client, mood_id)
        if cached:
            return cached
        raise

    saved = _cached(client, mood_id)
    if not saved:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Feedback gagal disimpan")
    return saved
