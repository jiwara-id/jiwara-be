-- =====================================================================
-- MIGRASI: Cek bentrok jadwal konsultasi
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (idempotent).
--
-- 1. Memastikan constraint appointment overlap tersedia.
-- 2. Menolak jadwal praktik mingguan yang tumpang tindih.
--
-- CATATAN: penambahan constraint akan gagal bila tabel sudah berisi data
-- appointment PENDING/CONFIRMED yang overlap. Bersihkan data tersebut dulu.
-- =====================================================================

create extension if not exists btree_gist;

-- ---------------------------------------------------------------------
-- 1. Constraint appointment overlap
-- ---------------------------------------------------------------------
do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'psychologist_appointments_no_overlap'
          and conrelid = 'public.psychologist_appointments'::regclass
    ) then
        alter table public.psychologist_appointments
            add constraint psychologist_appointments_no_overlap
            exclude using gist (
                id_psychologist with =,
                tstzrange(tanggal_mulai, tanggal_selesai) with &&
            )
            where (status in ('PENDING', 'CONFIRMED'));
    end if;
end;
$$;

-- ---------------------------------------------------------------------
-- 2. Jadwal praktik mingguan tidak boleh overlap
-- ---------------------------------------------------------------------
create or replace function public.protect_schedule_overlap()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    if new.is_active is not true then
        return new;
    end if;

    if exists (
        select 1
        from public.psychologist_schedules s
        where s.id_psychologist = new.id_psychologist
          and s.hari = new.hari
          and s.is_active = true
          and s.id_schedule <> new.id_schedule
          and s.jam_mulai < new.jam_selesai
          and s.jam_selesai > new.jam_mulai
    ) then
        raise exception 'Jadwal praktik tumpang tindih dengan jadwal lain pada hari yang sama'
            using errcode = '23P01';
    end if;

    return new;
end;
$$;

drop trigger if exists trg_protect_schedule_overlap on public.psychologist_schedules;
create trigger trg_protect_schedule_overlap
    before insert or update on public.psychologist_schedules
    for each row execute function public.protect_schedule_overlap();

-- ---------------------------------------------------------------------
-- Cek: constraint dan trigger harus ada
-- ---------------------------------------------------------------------
select 'constraint' as jenis, conname as nama
from pg_constraint
where conname = 'psychologist_appointments_no_overlap'
union all
select 'trigger', tgname
from pg_trigger
where tgname = 'trg_protect_schedule_overlap';
