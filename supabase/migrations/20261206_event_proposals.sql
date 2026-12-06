-- =====================================================================
-- MIGRASI: Pengajuan event lewat sistem
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (idempotent).
--
-- Alur:
--   user membuat DRAFT -> submit -> SUBMITTED -> admin review
--   APPROVED membuat events.status = DRAFT secara atomik.
-- =====================================================================

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------
-- 1. Tabel proposal
-- ---------------------------------------------------------------------
create table if not exists public.event_proposals (
    id_proposal        uuid primary key default gen_random_uuid(),
    id_user            uuid not null references public.profiles (id_user) on delete cascade,

    judul              varchar(200) not null,
    penyelenggara      varchar(150) not null,
    penyelenggara_info varchar(200),
    deskripsi          text,
    gambar_url         varchar(500),

    tanggal_mulai      timestamptz not null,
    tanggal_selesai    timestamptz not null,
    batas_pendaftaran  timestamptz,
    lokasi             text,
    type               varchar(20) not null check (type in ('ONLINE', 'OFFLINE')),
    link_meeting       varchar(500),

    harga              numeric(12, 2) not null default 0
                         constraint chk_event_proposal_harga check (harga >= 0),
    kapasitas          integer
                         constraint chk_event_proposal_kapasitas check (kapasitas is null or kapasitas > 0),

    kontak_email       varchar(255),
    kontak_telepon     varchar(30),

    status             varchar(20) not null default 'DRAFT'
                         constraint chk_event_proposal_status check (
                             status in ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'CANCELLED')
                         ),
    catatan_admin      text,
    id_event           uuid references public.events (id_event) on delete set null,
    reviewed_at        timestamptz,
    created_at         timestamptz not null default now(),
    updated_at         timestamptz not null default now(),

    constraint chk_event_proposal_waktu check (tanggal_selesai > tanggal_mulai),
    constraint chk_event_proposal_batas check (
        batas_pendaftaran is null or batas_pendaftaran <= tanggal_mulai
    )
);

comment on table public.event_proposals is
    'Proposal event dari user, direview admin sebelum menjadi events (DRAFT)';

create index if not exists idx_event_proposals_user
    on public.event_proposals (id_user, created_at desc);
create index if not exists idx_event_proposals_status
    on public.event_proposals (status, created_at desc);

drop trigger if exists trg_event_proposals_updated_at on public.event_proposals;
create trigger trg_event_proposals_updated_at
    before update on public.event_proposals
    for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------
-- 2. RLS
-- ---------------------------------------------------------------------
alter table public.event_proposals enable row level security;

drop policy if exists "event_proposals_select_own_or_admin" on public.event_proposals;
create policy "event_proposals_select_own_or_admin"
    on public.event_proposals for select
    to authenticated
    using (id_user = auth.uid() or public.is_admin());

drop policy if exists "event_proposals_insert_own" on public.event_proposals;
create policy "event_proposals_insert_own"
    on public.event_proposals for insert
    to authenticated
    with check (id_user = auth.uid() and status = 'DRAFT');

drop policy if exists "event_proposals_update_own_or_admin" on public.event_proposals;
create policy "event_proposals_update_own_or_admin"
    on public.event_proposals for update
    to authenticated
    using (id_user = auth.uid() or public.is_admin())
    with check (id_user = auth.uid() or public.is_admin());

-- ---------------------------------------------------------------------
-- 3. Proteksi insert & transisi status oleh user
-- ---------------------------------------------------------------------
create or replace function public.protect_event_proposal_insert()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    if coalesce(auth.role(), '') not in ('anon', 'authenticated') then
        return new;
    end if;

    new.id_user := auth.uid();
    new.status := 'DRAFT';
    new.catatan_admin := null;
    new.id_event := null;
    new.reviewed_at := null;
    return new;
end;
$$;

drop trigger if exists trg_protect_event_proposal_insert on public.event_proposals;
create trigger trg_protect_event_proposal_insert
    before insert on public.event_proposals
    for each row execute function public.protect_event_proposal_insert();

create or replace function public.protect_event_proposal_update()
returns trigger
language plpgsql
security definer set search_path = public
as $$
begin
    if coalesce(auth.role(), '') not in ('anon', 'authenticated') then
        return new;
    end if;

    if new.id_user is distinct from old.id_user then
        raise exception 'Pemilik proposal tidak dapat diubah' using errcode = '42501';
    end if;

    new.id_event := old.id_event;
    new.catatan_admin := old.catatan_admin;
    new.reviewed_at := old.reviewed_at;

    if new.status is distinct from old.status then
        if (old.status in ('DRAFT', 'REJECTED') and new.status = 'SUBMITTED')
           or (old.status in ('DRAFT', 'SUBMITTED', 'REJECTED') and new.status = 'CANCELLED') then
            null;
        else
            raise exception 'Perubahan status proposal tidak diizinkan' using errcode = '42501';
        end if;
    elsif old.status not in ('DRAFT', 'REJECTED') then
        raise exception 'Proposal hanya bisa diubah saat DRAFT atau REJECTED' using errcode = '42501';
    end if;

    if new.status = 'SUBMITTED' then
        if new.tanggal_selesai <= new.tanggal_mulai then
            raise exception 'Waktu selesai harus setelah waktu mulai' using errcode = '23514';
        end if;
        if new.tanggal_mulai <= now() then
            raise exception 'Waktu mulai harus di masa depan' using errcode = '23514';
        end if;
        if new.batas_pendaftaran is not null and new.batas_pendaftaran > new.tanggal_mulai then
            raise exception 'Batas pendaftaran tidak boleh setelah event dimulai' using errcode = '23514';
        end if;
        if new.type = 'OFFLINE' and coalesce(trim(new.lokasi), '') = '' then
            raise exception 'Lokasi wajib diisi untuk event tatap muka' using errcode = '23514';
        end if;
    end if;

    return new;
end;
$$;

drop trigger if exists trg_protect_event_proposal_update on public.event_proposals;
create trigger trg_protect_event_proposal_update
    before update on public.event_proposals
    for each row execute function public.protect_event_proposal_update();

-- ---------------------------------------------------------------------
-- 4. RPC review atomik (approve membuat event DRAFT)
-- ---------------------------------------------------------------------
create or replace function public.review_event_proposal(
    p_id_proposal uuid,
    p_status text,
    p_catatan text default null
)
returns public.event_proposals
language plpgsql
security definer set search_path = public
as $$
declare
    v_prop public.event_proposals%rowtype;
    v_id_event uuid;
begin
    select *
    into v_prop
    from public.event_proposals
    where id_proposal = p_id_proposal
    for update;

    if not found then
        raise exception 'Proposal event tidak ditemukan' using errcode = 'P0002';
    end if;

    if v_prop.status <> 'SUBMITTED' then
        raise exception 'Proposal event tidak menunggu review' using errcode = '42501';
    end if;

    if p_status = 'APPROVED' then
        insert into public.events (
            id_creator,
            penyelenggara,
            penyelenggara_info,
            judul,
            deskripsi,
            gambar_url,
            tanggal_mulai,
            tanggal_selesai,
            lokasi,
            type,
            link_meeting,
            harga,
            kapasitas,
            batas_pendaftaran,
            status
        ) values (
            null,
            v_prop.penyelenggara,
            v_prop.penyelenggara_info,
            v_prop.judul,
            v_prop.deskripsi,
            v_prop.gambar_url,
            v_prop.tanggal_mulai,
            v_prop.tanggal_selesai,
            v_prop.lokasi,
            v_prop.type,
            v_prop.link_meeting,
            v_prop.harga,
            v_prop.kapasitas,
            v_prop.batas_pendaftaran,
            'DRAFT'
        )
        returning id_event into v_id_event;

        update public.event_proposals
        set status = 'APPROVED',
            catatan_admin = nullif(trim(p_catatan), ''),
            id_event = v_id_event,
            reviewed_at = now()
        where id_proposal = p_id_proposal
        returning * into v_prop;

        insert into public.notifications (id_user, type, title, message, reference_id)
        values (
            v_prop.id_user,
            'EVENT_PROPOSAL',
            'Pengajuan event disetujui',
            'Proposal event "' || v_prop.judul || '" disetujui. Event disimpan sebagai draf dan akan dipublikasikan admin.',
            v_prop.id_proposal
        );
    elsif p_status = 'REJECTED' then
        if coalesce(trim(p_catatan), '') = '' then
            raise exception 'Catatan penolakan wajib diisi' using errcode = '23514';
        end if;

        update public.event_proposals
        set status = 'REJECTED',
            catatan_admin = p_catatan,
            reviewed_at = now()
        where id_proposal = p_id_proposal
        returning * into v_prop;

        insert into public.notifications (id_user, type, title, message, reference_id)
        values (
            v_prop.id_user,
            'EVENT_PROPOSAL',
            'Pengajuan event ditolak',
            'Proposal event "' || v_prop.judul || '" ditolak. Catatan admin: ' || p_catatan,
            v_prop.id_proposal
        );
    else
        raise exception 'Status review tidak valid' using errcode = '23514';
    end if;

    return v_prop;
end;
$$;

revoke execute on function public.review_event_proposal(uuid, text, text)
    from public, anon, authenticated;
grant execute on function public.review_event_proposal(uuid, text, text)
    to service_role;

-- ---------------------------------------------------------------------
-- Cek: tabel, policy, trigger, dan function harus ada
-- ---------------------------------------------------------------------
select 'tabel' as jenis, table_name as nama
from information_schema.tables
where table_schema = 'public' and table_name = 'event_proposals'
union all
select 'policy', policyname
from pg_policies
where schemaname = 'public' and tablename = 'event_proposals'
union all
select 'trigger', tgname
from pg_trigger
where tgname in ('trg_protect_event_proposal_insert', 'trg_protect_event_proposal_update');
