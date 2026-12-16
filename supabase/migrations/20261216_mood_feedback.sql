-- =====================================================================
-- MIGRASI: Feedback AI setelah check-in mood
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (idempotent).
--
-- Satu check-in mood punya paling banyak satu feedback. Hasil disimpan
-- supaya panggilan ke Gemini tidak berulang tiap halaman dibuka.
-- Baris hanya bisa dibaca dan dibuat oleh pemilik mood entry.
-- =====================================================================

create table if not exists public.mood_feedback (
    id_mood_entry       uuid primary key
                          references public.mood_entries (id_mood_entry) on delete cascade,
    ringkasan           text not null,
    saran               text not null,
    pertanyaan_refleksi text,
    mode                varchar(10) not null default 'normal'
                          check (mode in ('normal', 'care')),
    source              varchar(20) not null default 'ai'
                          check (source in ('ai', 'fallback')),
    model               varchar(60),
    created_at          timestamptz not null default now()
);

comment on table public.mood_feedback is
    'Feedback AI untuk satu check-in mood (privat, hanya pemilik mood entry)';
comment on column public.mood_feedback.mode is
    'normal = saran reflektif biasa, care = tekanan berat, arahkan ke bantuan manusia';
comment on column public.mood_feedback.source is
    'ai = dihasilkan Gemini, fallback = template lokal saat Gemini gagal';

create index if not exists idx_mood_feedback_created_at
    on public.mood_feedback (created_at);

-- ---------------------------------------------------------------------
-- RLS: hanya pemilik mood entry yang boleh membaca dan membuat feedback.
-- Tidak ada policy update/delete: feedback bersifat tetap (immutable).
-- ---------------------------------------------------------------------
alter table public.mood_feedback enable row level security;

drop policy if exists "mood_feedback_select_own" on public.mood_feedback;
create policy "mood_feedback_select_own"
    on public.mood_feedback for select
    to authenticated
    using (
        exists (
            select 1
            from public.mood_entries e
            where e.id_mood_entry = mood_feedback.id_mood_entry
              and e.id_user = auth.uid()
        )
    );

drop policy if exists "mood_feedback_insert_own" on public.mood_feedback;
create policy "mood_feedback_insert_own"
    on public.mood_feedback for insert
    to authenticated
    with check (
        exists (
            select 1
            from public.mood_entries e
            where e.id_mood_entry = mood_feedback.id_mood_entry
              and e.id_user = auth.uid()
        )
    );
