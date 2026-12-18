# Jiwara Backend

API FastAPI untuk Jiwara, ruang kesehatan mental dengan forum anonim, pelacak mood dan jurnal pribadi, konsultasi psikolog terverifikasi, serta event komunitas.

Produksi: `https://jiwara-be.vercel.app`
Dokumentasi API: `https://jiwara-be.vercel.app/docs`

## Apa yang ada di sini

Backend ini menjadi satu-satunya pintu masuk data untuk aplikasi Jiwara. Frontend tidak memanggil Supabase secara langsung untuk operasi aplikasi, hanya untuk sesi login dan Google OAuth.

Fitur yang ditangani:

- Registrasi dan login email, refresh token, logout, profil pengguna.
- Persona anonim untuk komunitas. Nama persona hanya boleh hasil generator, bukan ketikan pengguna.
- Check-in mood dan jurnal pribadi, dengan feedback AI opsional setelah check-in.
- Forum: kategori, post, jawaban, komentar, dan reaksi peluk.
- Onboarding psikolog, verifikasi admin, jadwal praktik, dan booking sesi.
- Chat pengguna dengan psikolog, termasuk penanda pesan dibaca.
- Catatan sesi psikolog yang privat. Hanya psikolog pemilik janji temu yang bisa membaca.
- Event, pendaftaran peserta, dan pengajuan event dari pengguna.
- Pembayaran simulasi untuk sesi dan event.
- Notifikasi dalam aplikasi yang dibuat otomatis oleh trigger database.
- Moderasi laporan konten dan pengguna oleh admin.
- Daftar kontak darurat yang bisa dibuka tanpa login.

## Stack

- FastAPI dan Pydantic v2
- supabase-py untuk query, auth, dan storage
- Postgres, Auth, dan Storage dari Supabase
- PyJWT untuk verifikasi token
- Deploy di Vercel

## Arsitektur

**Auth.** Supabase Auth menangani email dan password. Backend meneruskan register, login, dan refresh, lalu mengembalikan access token dan refresh token ke client. Setiap request yang butuh login membawa `Authorization: Bearer <access_token>`.

**Verifikasi token.** Token diverifikasi secara lokal memakai JWKS untuk project dengan algoritma ES256 atau RS256, atau `SUPABASE_JWT_SECRET` untuk project lama dengan HS256. Kalau verifikasi lokal gagal, backend jatuh ke `auth.get_user()` sebagai jalur lambat yang selalu benar, sehingga tidak ada request yang lolos tanpa identitas valid.

**Otorisasi.** Setiap request memakai client Supabase yang di-scope ke JWT pengguna. Aturan akses ditegakkan Row Level Security di Postgres, bukan dihitung ulang di Python. Endpoint hanya melakukan validasi input dan orkestrasi. Sumber kebijakan ada di [`supabase/supabase_schema.sql`](supabase/supabase_schema.sql).

**Operasi admin.** Verifikasi psikolog, review pengajuan event, moderasi paksa, dan upload file memakai `service_role` lewat client terpisah. Endpoint yang membutuhkannya akan menolak dengan pesan jelas kalau variabel tersebut kosong.

**Chat.** Frontend mengambil daftar percakapan dan pesan secara berkala lewat REST, dengan jeda 15 detik untuk daftar dan 5 detik untuk isi percakapan. Backend menyediakan kirim pesan, riwayat, dan penanda pesan sudah dibaca.

**Notifikasi.** Notifikasi dibuat oleh trigger `SECURITY DEFINER` di database, bukan oleh kode aplikasi. Ini menjaga notifikasi tetap muncul walau perubahan status dilakukan dari jalur mana pun, termasuk admin. Notifikasi chat digabung per percakapan: satu baris belum dibaca per pasangan pengirim dan penerima, bukan satu baris per pesan.

## Menjalankan secara lokal

macOS atau Linux:

```bash
cd jiwara-be
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Windows:

```bash
cd jiwara-be
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --reload
```

Setelah berjalan, Swagger ada di `http://127.0.0.1:8000/docs` dan health check di `http://127.0.0.1:8000/health`.

Menjalankan test:

```bash
.venv/bin/python -m pytest
```

## Variabel environment

| Variabel | Wajib | Keterangan |
| --- | --- | --- |
| `SUPABASE_URL` | ya | URL project Supabase |
| `SUPABASE_ANON_KEY` | ya | anon atau publishable key |
| `SUPABASE_SERVICE_ROLE_KEY` | untuk fitur admin | verifikasi psikolog, moderasi, upload storage, dan logout |
| `SUPABASE_JWT_SECRET` | opsional | hanya untuk project lama dengan HS256 |
| `CORS_ORIGINS` | opsional | daftar origin frontend dipisah koma. Ganti dari `*` sebelum produksi |
| `ADMIN_ACCESS_KEY` | untuk panel admin | kunci akses endpoint `/admin/check` |
| `GEMINI_API_KEY` | opsional | kalau kosong, feedback mood memakai template lokal |
| `GEMINI_MODEL` | opsional | default `gemini-2.5-flash` |
| `GEMINI_TIMEOUT_SECONDS` | opsional | default `8` detik |
| `KOMISI_PERSEN_PSIKOLOG` | opsional | persentase komisi sesi, default `15` |
| `KOMISI_PERSEN_EVENT` | opsional | persentase komisi event, default `10` |
| `BIAYA_LAYANAN` | opsional | biaya layanan per transaksi, default `2500` |
| `BATAS_BAYAR_MENIT` | opsional | masa berlaku tagihan, default `30` menit |
| `PAYMENTS_SIMULATION_ENABLED` | opsional | default `true`. Set `false` kalau payment gateway nyata sudah dipasang |

## Struktur folder

```
app/
  core/        konfigurasi, koneksi Supabase, auth dan JWT, mapping error, rate limit
  schemas/     model request dan response per domain
  services/    akses data, validasi domain, penanganan error
  routers/     endpoint FastAPI, satu file per domain
  main.py      perakitan aplikasi
supabase/
  supabase_schema.sql   skema lengkap untuk instalasi baru
  migrations/           migration incremental untuk database yang sudah berjalan
tests/                  test untuk batas keamanan, persona, dan catatan sesi
```

## Peta endpoint

| Domain | Prefix | Isi |
| --- | --- | --- |
| Auth | `/auth` | register, login, refresh, logout, me |
| Profil dan persona | `/profiles` | profil sendiri, persona anonim |
| Mood dan jurnal | `/wellness` | mood entry, jurnal, feedback AI check-in |
| Forum | `/forum` | kategori, post, jawaban, komentar, peluk |
| Psikolog | `/psychologists` | direktori, onboarding, jadwal, verifikasi |
| Janji temu | `/appointments` | booking, daftar, ubah status, catatan sesi |
| Chat | `/chat` | percakapan dan pesan |
| Event | `/events` | daftar event, pendaftaran, event publik untuk landing page |
| Pengajuan event | `/event-proposals` | draft, submit, cancel |
| Admin | `/admin` | verifikasi psikolog, pengajuan event, event, pembayaran, laporan |
| Pembayaran | `/payments` | tagihan, simulasi lunas, pembatalan |
| Notifikasi | `/notifications` | daftar, tandai dibaca |
| Laporan | `/reports` | lapor konten atau pengguna, moderasi admin |
| Kontak darurat | `/emergency-contacts` | hotline krisis, bisa diakses tanpa login |
| File | `/storage/upload/{bucket}` | avatar, foto persona, gambar event, dokumen verifikasi, lampiran chat |

Detail request, response, dan status code ada di Swagger.

Bucket Supabase Storage yang perlu dibuat dengan nama persis, semuanya publik:

| Bucket | Batas | Tipe file |
| --- | --- | --- |
| `avatars` | 2 MB | png, jpeg, webp |
| `profile-images` | 5 MB | png, jpeg, webp |
| `personas` | 2 MB | png, jpeg, webp |
| `events` | 5 MB | png, jpeg, webp |
| `verification-docs` | 10 MB | pdf, png, jpeg |
| `chat-attachments` | 15 MB | png, jpeg, webp, mp3, wav, webm |

Upload lewat backend memakai `service_role` dan mengembalikan URL publik, jadi pengguna tidak perlu policy tambahan di bucket. Tipe file dan ukuran divalidasi per bucket di `app/services/storage_service.py`. Ekstensi file ditentukan dari `content_type` yang lolos validasi, bukan dari nama file kiriman pengguna.

Batas body request Vercel sekitar 4,5 MB. Bucket yang batasnya lebih besar dari itu (`verification-docs` 10 MB, `chat-attachments` 15 MB) akan ditolak platform sebelum sampai ke backend kalau dijalankan di Vercel.

## Alur yang perlu diketahui

1. **Onboarding psikolog.** Signup selalu membuat role `USER`. Pengguna mengisi data praktik, menambah minimal satu jadwal, lalu memanggil `POST /psychologists/me/submit`. Role `PSYCHOLOGIST` baru diberikan otomatis saat admin menetapkan `VERIFIED`. Sebelum itu, psikolog tidak muncul di direktori dan tidak bisa menerima booking.
2. **Booking sesi.** Slot dicek terhadap jadwal praktik mingguan dan janji temu yang masih aktif. Constraint `psychologist_appointments_no_overlap` menolak dua sesi yang jamnya tumpang tindih untuk psikolog yang sama, dan API membalas `409`.
3. **Catatan sesi.** Psikolog menulis catatan lewat `PUT /appointments/{id}/session-note`. Tabel `session_notes` punya RLS yang hanya mengizinkan psikolog pemilik janji temu membaca dan menulis. Klien tidak punya policy sama sekali, dan field `catatan_sesi` selalu `null` untuk klien.
4. **Pengajuan event.** Pengguna membuat proposal lewat `/event-proposals`, admin mereview lewat `/admin/event-proposals`. Approval menghasilkan event `DRAFT`, admin tetap mempublikasikan lewat `PATCH /admin/events/{id}`.
5. **Pembayaran.** Satu janji temu atau satu pasangan event dan pengguna hanya boleh punya satu tagihan aktif. Ini dijaga unique index parsial. Mode simulasi dipakai untuk demo dan lomba, bukan transaksi nyata.
6. **Feedback mood.** Feedback dipanggil tepat setelah check-in berhasil, bukan saat halaman dibuka, supaya satu check-in maksimal satu panggilan Gemini. Kalau API key kosong, Gemini error, atau keluaran memuat istilah diagnosis, endpoint membalas template lokal dengan `source: "fallback"`. Mood berat memakai `mode: "care"` dan mengarahkan pengguna ke bantuan manusia.
7. **Pendaftaran event berbayar.** Peserta baru tercatat setelah pembayaran berstatus `PAID`. Event gratis langsung mendaftarkan peserta.

## Keamanan

- Kolom `profiles.role` dilindungi trigger `protect_profile_role`. Pengguna tidak bisa menaikkan role sendiri lewat API.
- Nama persona wajib hasil generator `<frasa> #<dua digit>`. Nama lain ditolak `400`, baik saat membuat maupun mengubah persona.
- Dokumen verifikasi, catatan sesi, mood, dan jurnal hanya bisa dibaca pemiliknya lewat RLS.
- Upload dibatasi tipe dan ukuran per bucket, dan router berhenti membaca stream begitu ukuran melewati batas.
- Rate limit per IP: register 5 per jam, login 10 per 5 menit, refresh 60 per menit, admin 120 per menit, feedback mood 6 per 10 menit, upload 30 per jam, pembuatan tagihan 20 per 10 menit.
- `service_role` hanya dipakai di server. Tidak ada key rahasia yang dikirim ke client.

## Batasan saat ini

- Rate limit disimpan di memori proses, jadi berlaku per instance. Di Vercel dengan beberapa instance, batas efektif lebih longgar dari angka di atas. Kuota global butuh Redis atau tabel di database.
- Pembayaran masih simulasi. Tidak ada integrasi payment gateway.
- Notifikasi hanya di dalam aplikasi. Belum ada email atau push notification.
- Chat memakai Supabase Realtime langsung dari frontend, jadi koneksi realtime bergantung pada konfigurasi project Supabase.
- Upload file besar tidak bisa lewat Vercel karena batas body request platform.

## Konteks lomba

Deployment produksi berisi data demo: beberapa psikolog terverifikasi dengan jadwal, event mendatang, dan diskusi komunitas, supaya halaman tidak kosong saat dinilai. Akun demo disiapkan terpisah dan tidak ditulis di dokumen ini.

Untuk memeriksa backend secara cepat:

```bash
curl https://jiwara-be.vercel.app/health
curl https://jiwara-be.vercel.app/events/public?limit=6
```

Endpoint lain membutuhkan token login. Alur lengkapnya bisa dicoba lewat aplikasi di `https://www.jiwara.web.id`.
