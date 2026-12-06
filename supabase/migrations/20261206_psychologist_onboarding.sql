-- =====================================================================
-- MIGRASI: Onboarding pendaftaran psikolog
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (idempotent).
--
-- Alur baru:
--   DRAFT -> submit -> PENDING -> VERIFIED / REJECTED
--
-- Perubahan penting:
--   - user tidak bisa insert/ubah status verifikasi sendiri;
--   - semua signup baru menjadi USER;
--   - role PSYCHOLOGIST diberikan saat admin menetapkan VERIFIED.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Status DRAFT + kolom timestamp onboarding
-- ---------------------------------------------------------------------
alter table public.psychologists
    drop constraint if exists psychologists_verification_status_check;

alter table public.psychologists
    add constraint psychologists_verification_status_check
    check (verification_status in ('DRAFT', 'PENDING', 'VERIFIED', 'REJECTED'));

alter table public.psychologists
    alter column verification_status set default 'DRAFT';

alter table public.psychologists
    add column if not exists submitted_at timestamptz,
    add column if not exists verified_at timestamptz;

comment on column public.psychologists.verification_status is
    'DRAFT (belum submit), PENDING (menunggu review), VERIFIED (disetujui), REJECTED (ditolak)';
comment on column public.psychologists.submitted_at is
    'Waktu pengajuan dikirim untuk direview admin';
comment on column public.psychologists.verified_at is
    'Waktu admin menyetujui pengajuan';

-- ---------------------------------------------------------------------
-- 2. Insert oleh user selalu DRAFT
--    Sebelumnya user bisa insert verification_status=VERIFIED langsung.
-- ---------------------------------------------------------------------
create or replace function public.protect_psychologist_insert()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    if coalesce(auth.role(), '') not in ('anon', 'authenticated') then
        return new;
    end if;

    new.id_user := auth.uid();
    new.verification_status := 'DRAFT';
    new.catatan_verifikasi := null;
    new.submitted_at := null;
    new.verified_at := null;
    return new;
end;
$$;

drop trigger if exists trg_protect_psychologist_insert on public.psychologists;
create trigger trg_protect_psychologist_insert
    before insert on public.psychologists
    for each row execute function public.protect_psychologist_insert();

-- ---------------------------------------------------------------------
-- 3. Update oleh user tidak boleh menyentuh field verifikasi
--    Perubahan data legal saat VERIFIED mengembalikan status ke PENDING.
--    Perubahan saat DRAFT/REJECTED tidak otomatis submit.
-- ---------------------------------------------------------------------
create or replace function public.protect_verification_status()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    if coalesce(auth.role(), '') <> 'service_role' and not public.is_admin() then
        new.verification_status := old.verification_status;
        new.catatan_verifikasi := old.catatan_verifikasi;
        new.submitted_at := old.submitted_at;
        new.verified_at := old.verified_at;

        if new.nomor_himpsi is distinct from old.nomor_himpsi
           or new.nomor_sipp is distinct from old.nomor_sipp
           or new.dokumen_verifikasi_url is distinct from old.dokumen_verifikasi_url then
            if old.verification_status = 'VERIFIED' then
                new.verification_status := 'PENDING';
                new.verified_at := null;
                new.submitted_at := now();
            elsif old.verification_status in ('DRAFT', 'REJECTED') then
                new.verification_status := old.verification_status;
            end if;
        end if;
    end if;
    return new;
end;
$$;

-- ---------------------------------------------------------------------
-- 4. Signup baru selalu USER
-- ---------------------------------------------------------------------
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    insert into public.profiles (id_user, nama_lengkap, username, role)
    values (
        new.id,
        coalesce(new.raw_user_meta_data ->> 'nama_lengkap', 'Pengguna Baru'),
        coalesce(new.raw_user_meta_data ->> 'username', 'user_' || substr(new.id::text, 1, 8)),
        'USER'
    );
    return new;
end;
$$;

-- Bersihkan role lama yang belum punya pengajuan VERIFIED.
update public.profiles p
set role = 'USER'
where p.role = 'PSYCHOLOGIST'
  and not exists (
      select 1
      from public.psychologists ps
      where ps.id_user = p.id_user
        and ps.verification_status = 'VERIFIED'
  );

-- ---------------------------------------------------------------------
-- 5. Sinkronisasi role saat admin memutuskan verifikasi
-- ---------------------------------------------------------------------
create or replace function public.sync_psychologist_role()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    if new.verification_status = 'VERIFIED' then
        update public.profiles
        set role = 'PSYCHOLOGIST'
        where id_user = new.id_user
          and role <> 'ADMIN';
    elsif new.verification_status = 'REJECTED' then
        update public.profiles
        set role = 'USER'
        where id_user = new.id_user
          and role <> 'ADMIN';
    end if;
    return new;
end;
$$;

drop trigger if exists trg_sync_psychologist_role on public.psychologists;
create trigger trg_sync_psychologist_role
    after insert or update of verification_status on public.psychologists
    for each row execute function public.sync_psychologist_role();

-- Pastikan akun yang sudah VERIFIED mendapat role yang benar.
update public.profiles p
set role = 'PSYCHOLOGIST'
where p.role <> 'ADMIN'
  and p.role <> 'PSYCHOLOGIST'
  and exists (
      select 1
      from public.psychologists ps
      where ps.id_user = p.id_user
        and ps.verification_status = 'VERIFIED'
  );

-- ---------------------------------------------------------------------
-- Cek: status DRAFT, kolom baru, trigger, dan role hasil sinkron
-- ---------------------------------------------------------------------
select 'kolom' as jenis, column_name as nama
from information_schema.columns
where table_schema = 'public'
  and table_name = 'psychologists'
  and column_name in ('submitted_at', 'verified_at')
union all
select 'trigger', tgname
from pg_trigger
where tgname in ('trg_protect_psychologist_insert', 'trg_sync_psychologist_role');
