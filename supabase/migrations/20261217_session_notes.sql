-- =====================================================================
-- MIGRASI: Catatan sesi privat untuk psikolog
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (idempotent).
--
-- Satu appointment punya paling banyak satu catatan. Catatan hanya boleh
-- dibaca dan ditulis oleh psikolog pemilik appointment. Klien tidak punya
-- policy sama sekali, jadi PostgREST mengembalikan 0 baris untuk mereka.
-- =====================================================================

create table if not exists public.session_notes (
    id_note         uuid primary key default gen_random_uuid(),
    id_appointment  uuid not null unique
                      references public.psychologist_appointments (id_appointment) on delete cascade,
    id_psychologist uuid not null
                      references public.psychologists (id_psychologist) on delete cascade,
    catatan         text not null
                      check (char_length(btrim(catatan)) between 1 and 5000),
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now()
);

comment on table public.session_notes is
    'Catatan sesi privat psikolog; hanya psikolog pemilik appointment yang boleh membaca';
comment on column public.session_notes.catatan is
    'Observasi psikolog, tidak pernah ditampilkan ke klien';

create index if not exists idx_session_notes_id_psychologist
    on public.session_notes (id_psychologist);

-- id_psychologist selalu diambil dari appointment, bukan dari body request.
create or replace function public.set_session_note_psychologist()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    select a.id_psychologist
      into new.id_psychologist
      from public.psychologist_appointments a
     where a.id_appointment = new.id_appointment;

    if new.id_psychologist is null then
        raise exception 'Janji temu tidak ditemukan' using errcode = '23503';
    end if;

    new.catatan := btrim(new.catatan);
    return new;
end;
$$;

drop trigger if exists trg_session_notes_psychologist on public.session_notes;
create trigger trg_session_notes_psychologist
    before insert or update on public.session_notes
    for each row execute function public.set_session_note_psychologist();

drop trigger if exists trg_session_notes_updated_at on public.session_notes;
create trigger trg_session_notes_updated_at
    before update on public.session_notes
    for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------
-- RLS: hanya psikolog pemilik appointment.
-- ---------------------------------------------------------------------
alter table public.session_notes enable row level security;

drop policy if exists "session_notes_select_own" on public.session_notes;
create policy "session_notes_select_own"
    on public.session_notes for select
    to authenticated
    using (
        exists (
            select 1
            from public.psychologists p
            where p.id_user = auth.uid()
              and p.id_psychologist = session_notes.id_psychologist
              and exists (
                  select 1
                  from public.psychologist_appointments a
                  where a.id_appointment = session_notes.id_appointment
                    and a.id_psychologist = session_notes.id_psychologist
              )
        )
    );

drop policy if exists "session_notes_insert_own" on public.session_notes;
create policy "session_notes_insert_own"
    on public.session_notes for insert
    to authenticated
    with check (
        exists (
            select 1
            from public.psychologists p
            where p.id_user = auth.uid()
              and p.id_psychologist = session_notes.id_psychologist
              and exists (
                  select 1
                  from public.psychologist_appointments a
                  where a.id_appointment = session_notes.id_appointment
                    and a.id_psychologist = session_notes.id_psychologist
              )
        )
    );

drop policy if exists "session_notes_update_own" on public.session_notes;
create policy "session_notes_update_own"
    on public.session_notes for update
    to authenticated
    using (
        exists (
            select 1
            from public.psychologists p
            where p.id_user = auth.uid()
              and p.id_psychologist = session_notes.id_psychologist
        )
    )
    with check (
        exists (
            select 1
            from public.psychologists p
            where p.id_user = auth.uid()
              and p.id_psychologist = session_notes.id_psychologist
              and exists (
                  select 1
                  from public.psychologist_appointments a
                  where a.id_appointment = session_notes.id_appointment
                    and a.id_psychologist = session_notes.id_psychologist
              )
        )
    );

drop policy if exists "session_notes_delete_own" on public.session_notes;
create policy "session_notes_delete_own"
    on public.session_notes for delete
    to authenticated
    using (
        exists (
            select 1
            from public.psychologists p
            where p.id_user = auth.uid()
              and p.id_psychologist = session_notes.id_psychologist
        )
    );
