# Jiwara — Backend

API FastAPI untuk aplikasi kesehatan mental **Jiwara** (forum anonim, mood tracker,
journal pribadi, konsultasi psikolog, event, dan moderasi). Database & auth dipakai
langsung dari **Supabase** (Postgres + Auth + Storage); backend ini adalah satu-satunya
pintu masuk API — frontend tidak perlu memanggil Supabase secara langsung.

## Arsitektur singkat

- **Auth**: Supabase Auth (email/password). Backend meneruskan sign up/login/refresh
  ke Supabase lalu mengembalikan access & refresh token ke client.
- **Otorisasi**: setiap request yang butuh login membawa `Authorization: Bearer <access_token>`.
  Token diverifikasi lokal (JWKS untuk project baru yang pakai ES256/RS256, atau
  `SUPABASE_JWT_SECRET` untuk project lama yang masih HS256) tanpa panggil Auth API
  tiap request — kalau verifikasi lokal gagal karena sebab apa pun, backend otomatis
  fallback ke `auth.get_user()` (lebih lambat tapi selalu benar).
- **Query ke database**: setiap request memakai *client Supabase yang di-scope ke JWT
  user* (`postgrest.auth(token)`), jadi semua aturan akses **ditegakkan oleh Row Level
  Security (RLS) di Postgres**, bukan dihitung ulang di Python. Endpoint di backend ini
  pada dasarnya validasi input + orkestrasi, sementara "siapa boleh apa" mengikuti
  kebijakan di [`supabase/supabase_schema.sql`](supabase/supabase_schema.sql).
- **Operasi admin/bypass-RLS** (verifikasi psikolog, moderasi paksa, upload file) pakai
  `service_role` key lewat client terpisah.
- **Chat**: realtime dipegang oleh **Supabase Realtime** langsung dari frontend
  (subscribe ke tabel `messages`); backend hanya menyediakan REST untuk kirim/lihat
  pesan dan menandai sudah dibaca.

## Menjalankan secara lokal

```bash
cd jiwara-be
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
cp .env.example .env          # lalu isi nilai di .env (lihat bawah)
uvicorn app.main:app --reload
```

Buka `http://127.0.0.1:8000/docs` untuk Swagger UI interaktif.

### Isi `.env`

| Variabel | Wajib? | Keterangan |
| --- | --- | --- |
| `SUPABASE_URL` | ya | URL project (Project Settings → API) |
| `SUPABASE_ANON_KEY` | ya | anon/publishable key |
| `SUPABASE_SERVICE_ROLE_KEY` | untuk fitur admin | dipakai untuk verifikasi psikolog, moderasi, upload storage, dan logout (revoke token). Endpoint yang butuh ini akan menolak dengan pesan jelas kalau kosong. |
| `SUPABASE_JWT_SECRET` | opsional | hanya relevan untuk project lama yang masih menandatangani JWT dengan HS256. Project baru (ES256/RS256) diverifikasi otomatis lewat JWKS, tidak butuh variabel ini. |
| `CORS_ORIGINS` | opsional | daftar origin frontend dipisah koma. **Ganti dari `*` sebelum production** — browser menolak `*` dikombinasikan dengan cookie/credential. |
| `GEMINI_API_KEY` | untuk feedback AI | API key Google AI Studio. Kalau kosong, feedback check-in mood otomatis memakai template lokal (`source: "fallback"`). |
| `GEMINI_MODEL` | opsional | default `gemini-2.5-flash`. |
| `GEMINI_TIMEOUT_SECONDS` | opsional | batas tunggu panggilan Gemini, default `8` detik. |
| `PAYMENTS_SIMULATION_ENABLED` | opsional | default `true`. Set `false` saat payment gateway nyata dipasang supaya user tidak bisa menandai tagihannya sendiri lunas lewat `POST /payments/{id}/simulate-paid`. |

## Struktur folder

```
app/
  core/        konfigurasi, koneksi Supabase, auth/JWT, mapping error
  schemas/     model request/response (Pydantic) per domain
  services/    logika akses data (bungkus supabase-py + penanganan error)
  routers/     endpoint FastAPI, satu file per domain
  main.py      perakitan FastAPI app
supabase/
  supabase_schema.sql   skema database untuk instalasi baru
  migrations/           migration incremental untuk database yang sudah berjalan
```

## Peta endpoint

| Domain | Prefix | Contoh |
| --- | --- | --- |
| Auth | `/auth` | register, login, refresh, logout, me |
| Profil & Persona | `/profiles` | lihat profil, edit profil sendiri, kelola persona anonim |
| Mood & Journal | `/wellness` | CRUD mood entry & jurnal pribadi (privat, hanya pemilik). Feedback AI check-in mood di `/wellness/moods/{id}/feedback` |
| Forum | `/forum` | kategori, post, jawaban, komentar, "peluk" (hug) |
| Psikolog | `/psychologists`, `/appointments` | onboarding, verifikasi, jadwal, booking konsultasi |
| Chat | `/chat` | percakapan & pesan user↔psikolog |
| Event | `/events` | daftar event, pendaftaran peserta. `/events/public` menampilkan event mendatang untuk landing page tanpa login |
| Pengajuan event | `/event-proposals` | draft, submit, cancel proposal event |
| Admin | `/admin` | verifikasi psikolog, review proposal event, kelola event, pembayaran |
| Pembayaran (simulasi) | `/payments` | Rincian biaya, buat tagihan, simulasi lunas, batalkan |
| Notifikasi | `/notifications` | daftar notifikasi, tandai dibaca |
| Laporan | `/reports` | lapor konten/user, moderasi oleh admin |
| Kontak darurat | `/emergency-contacts` | daftar hotline krisis (publik, tanpa login) |
| File | `/storage/upload/{bucket}` | upload avatar/foto persona/gambar event/dokumen verifikasi/lampiran chat |

Detail lengkap tiap endpoint (request/response, status code) ada di Swagger `/docs`.

### Bucket Supabase Storage yang perlu dibuat

Endpoint upload mengasumsikan bucket berikut sudah dibuat di **Storage** dashboard
Supabase (nama harus persis sama): `avatars`, `personas`, `events`,
`verification-docs`, `chat-attachments`. Backend memvalidasi tipe file & ukuran per
bucket sebelum upload (lihat `app/services/storage_service.py`). Router berhenti
membaca stream begitu ukuran melewati batas, dan ekstensi file ditentukan dari
`content_type` yang lolos validasi, bukan dari nama file kiriman user.

Batas body request Vercel sekitar 4,5 MB, jadi bucket berukuran lebih besar
(`verification-docs` 10 MB, `chat-attachments` 15 MB) akan ditolak platform sebelum
sampai ke backend kalau di-deploy di Vercel.

## Catatan penting / rekomendasi

1. **Onboarding psikolog**: signup selalu membuat role `USER`. Pengguna mengisi data
   psikolog, menambah minimal satu jadwal praktik, lalu memanggil
   `POST /psychologists/me/submit`. Role `PSYCHOLOGIST` baru diberikan otomatis saat
   admin menetapkan `VERIFIED`.
2. **Pengajuan event**: user membuat proposal lewat `/event-proposals`, admin review
   lewat `/admin/event-proposals`. Approve menghasilkan event berstatus `DRAFT`; admin
   tetap mempublikasikan lewat `PATCH /admin/events/{id}`.
3. **Role self-escalation**: kolom `profiles.role` dilindungi trigger
   `protect_profile_role`. User tidak bisa menaikkan role sendiri lewat API.
4. **Notifikasi otomatis terbatas**: notifikasi in-app dibuat otomatis untuk hasil
   verifikasi psikolog dan review proposal event. Notifikasi untuk aktivitas forum,
   chat, atau appointment lain masih manual.
5. **Bentrok jadwal**: appointment overlap dijaga constraint
   `psychologist_appointments_no_overlap`; jadwal praktik mingguan dijaga trigger
   `trg_protect_schedule_overlap`. Keduanya dibalas `409` oleh API.
6. **Feedback AI check-in mood**: feedback dibuat lewat
   `POST /wellness/moods/{id}/feedback` (idempotent, hasil disimpan di tabel
   `mood_feedback`). Frontend memanggilnya tepat setelah check-in berhasil, bukan
   saat halaman dibuka, supaya panggilan Gemini maksimal satu per check-in. Kalau
   `GEMINI_API_KEY` kosong, Gemini error, atau keluarannya memuat istilah diagnosis,
   endpoint membalas template lokal dengan `source: "fallback"`. Mood berat
   (`Cemas`/`Sedih` intensitas 4 sampai 5 atau catatan mengandung kata krisis)
   memakai `mode: "care"` dan mengarahkan user ke bantuan manusia.
7. Semua endpoint sudah diuji langsung ke project Supabase yang kamu konfigurasi
   (register → login → CRUD di tiap domain → cleanup), termasuk kasus RLS
   forbidden (403), constraint bentrok jadwal appointment (409), dan validasi input
   (422).
8. **Rate limit**: `/auth/register` (5/jam), `/auth/login` (10/5 menit),
   `/auth/refresh` (60/menit), `/admin/check` (5/menit), seluruh `/admin/*`
   (120/menit), feedback mood (6/10 menit), upload (30/jam), dan pembuatan tagihan
   (20/10 menit) dibatasi per IP di `app/core/ratelimit.py`. Hitungan disimpan di
   memori proses, jadi batasnya berlaku per instance, bukan kuota global: di Vercel
   serverless beberapa instance bisa melayani permintaan sekaligus. Untuk kuota
   global, ganti penyimpanan ke Redis atau tabel di database.
9. **Nama persona komunitas**: wajib samaran, hanya boleh hasil generator
   `<frasa> #<dua digit>`. Backend menolak nama lain dengan `400` di
   `POST`/`PATCH /profiles/me/persona` (lihat `app/services/persona_names.py`).
   Daftar frasa di sana harus sama dengan `PERSONA_WORDS` di
   `jiwara-fe/src/service/forumService.js`; kalau diubah, ubah keduanya.
