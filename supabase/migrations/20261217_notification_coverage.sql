-- =====================================================================
-- MIGRASI: Notifikasi untuk semua alur utama
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (idempotent).
--
-- Semua notifikasi ditulis oleh trigger SECURITY DEFINER supaya jalur tulis
-- apa pun (API user, service role, cron expire, panel admin) ikut tercakup.
-- RLS notifications tetap select/update milik sendiri; tidak ada insert policy.
--
-- Tipe baru:
--   CHAT_MESSAGE           reference_id = id_conversation
--   APPOINTMENT_CONFIRMED  reference_id = id_appointment
--   APPOINTMENT_CANCELLED  reference_id = id_appointment
--   PAYMENT_PAID           reference_id = id_payment
--   PAYMENT_EXPIRED        reference_id = id_payment
--   EVENT_REGISTERED       reference_id = id_event
--   REPORT_RESOLVED        reference_id = id_report
-- =====================================================================

-- Index untuk pencarian notifikasi chat yang belum dibaca (coalescing).
create index if not exists idx_notifications_chat_unread
    on public.notifications (id_user, reference_id)
    where type = 'CHAT_MESSAGE' and is_read = false;

-- ---------------------------------------------------------------------
-- 1. Pesan baru
-- Maksimal satu notifikasi belum dibaca per (penerima, conversation).
-- Kiriman berikutnya memperbarui baris yang sama dan menaikkannya ke atas.
-- ---------------------------------------------------------------------
create or replace function public.notify_new_message()
returns trigger
language plpgsql
security definer set search_path = public
as $$
declare
    v_recipient    uuid;
    v_sender_name  text;
    v_existing_id  uuid;
begin
    if new.id_sender is null then
        return new;
    end if;

    select case
               when c.id_user = new.id_sender then p.id_user
               else c.id_user
           end
      into v_recipient
      from public.conversations c
      join public.psychologists p on p.id_psychologist = c.id_psychologist
     where c.id_conversation = new.id_conversation;

    if v_recipient is null or v_recipient = new.id_sender then
        return new;
    end if;

    v_sender_name := 'Seseorang';
    select coalesce(nullif(btrim(pr.nama_lengkap), ''), 'Seseorang')
      into v_sender_name
      from public.profiles pr
     where pr.id_user = new.id_sender;

    select n.id_notification
      into v_existing_id
      from public.notifications n
     where n.id_user = v_recipient
       and n.type = 'CHAT_MESSAGE'
       and n.reference_id = new.id_conversation
       and n.is_read = false
     limit 1;

    if v_existing_id is not null then
        update public.notifications
           set message = v_sender_name || ' mengirim pesan baru. Buka percakapan untuk membalas.',
               created_at = now()
         where id_notification = v_existing_id;
    else
        insert into public.notifications (id_user, type, title, message, reference_id)
        values (
            v_recipient,
            'CHAT_MESSAGE',
            'Pesan baru dari ' || v_sender_name,
            v_sender_name || ' mengirim pesan baru. Buka percakapan untuk membalas.',
            new.id_conversation
        );
    end if;

    return new;
end;
$$;

drop trigger if exists trg_notify_new_message on public.messages;
create trigger trg_notify_new_message
    after insert on public.messages
    for each row execute function public.notify_new_message();

-- ---------------------------------------------------------------------
-- 2. Status janji temu
-- CONFIRMED -> klien. CANCELLED -> pihak yang bukan pelaku pembatalan.
-- Kalau auth.uid() null (expire_payments lewat service role), klien saja.
-- ---------------------------------------------------------------------
create or replace function public.notify_appointment_status()
returns trigger
language plpgsql
security definer set search_path = public
as $$
declare
    v_actor        uuid := auth.uid();
    v_client       uuid;
    v_psychologist uuid;
    v_psy_name     text;
    v_client_name  text;
    v_waktu        text;
begin
    if new.status is not distinct from old.status then
        return new;
    end if;

    select a.id_user, p.id_user,
           coalesce(nullif(btrim(p.nama_profesional), ''), 'Psikolog'),
           coalesce(nullif(btrim(pr.nama_lengkap), ''), 'Klien'),
           to_char(a.tanggal_mulai at time zone 'Asia/Jakarta', 'DD/MM/YYYY HH24:MI')
      into v_client, v_psychologist, v_psy_name, v_client_name, v_waktu
      from public.psychologist_appointments a
      join public.psychologists p on p.id_psychologist = a.id_psychologist
      left join public.profiles pr on pr.id_user = a.id_user
     where a.id_appointment = new.id_appointment;

    if new.status = 'CONFIRMED' then
        if v_client is not null and v_client is distinct from v_actor then
            insert into public.notifications (id_user, type, title, message, reference_id)
            values (
                v_client,
                'APPOINTMENT_CONFIRMED',
                'Sesi dikonfirmasi',
                'Sesi dengan ' || v_psy_name || ' pada ' || v_waktu || ' WIB sudah dikonfirmasi.',
                new.id_appointment
            );
        end if;
        return new;
    end if;

    if new.status = 'CANCELLED' and old.status in ('PENDING', 'CONFIRMED') then
        if v_actor is null then
            insert into public.notifications (id_user, type, title, message, reference_id)
            values (
                v_client,
                'APPOINTMENT_CANCELLED',
                'Sesi dibatalkan',
                'Sesi dengan ' || v_psy_name || ' pada ' || v_waktu || ' WIB dibatalkan.',
                new.id_appointment
            );
        else
            if v_client is not null and v_client is distinct from v_actor then
                insert into public.notifications (id_user, type, title, message, reference_id)
                values (
                    v_client,
                    'APPOINTMENT_CANCELLED',
                    'Sesi dibatalkan',
                    'Sesi dengan ' || v_psy_name || ' pada ' || v_waktu || ' WIB dibatalkan.',
                    new.id_appointment
                );
            end if;
            if v_psychologist is not null and v_psychologist is distinct from v_actor then
                insert into public.notifications (id_user, type, title, message, reference_id)
                values (
                    v_psychologist,
                    'APPOINTMENT_CANCELLED',
                    'Klien membatalkan sesi',
                    v_client_name || ' membatalkan sesi pada ' || v_waktu || ' WIB.',
                    new.id_appointment
                );
            end if;
        end if;
    end if;

    return new;
end;
$$;

drop trigger if exists trg_notify_appointment_status on public.psychologist_appointments;
create trigger trg_notify_appointment_status
    after update of status on public.psychologist_appointments
    for each row execute function public.notify_appointment_status();

-- ---------------------------------------------------------------------
-- 3. Status pembayaran
-- PAID -> pemilik tagihan. EXPIRED -> pemilik tagihan.
-- Event berbayar juga mendapat EVENT_REGISTERED dari trigger peserta.
-- ---------------------------------------------------------------------
create or replace function public.notify_payment_status()
returns trigger
language plpgsql
security definer set search_path = public
as $$
declare
    v_label text;
begin
    if new.status is not distinct from old.status then
        return new;
    end if;

    v_label := case new.jenis
        when 'APPOINTMENT' then 'sesi konsultasi'
        else 'pendaftaran event'
    end;

    if new.status = 'PAID' then
        insert into public.notifications (id_user, type, title, message, reference_id)
        values (
            new.id_user,
            'PAYMENT_PAID',
            'Pembayaran berhasil',
            'Pembayaran ' || v_label || ' sebesar Rp' || new.total::text || ' sudah diterima.',
            new.id_payment
        );
    elsif new.status = 'EXPIRED' then
        insert into public.notifications (id_user, type, title, message, reference_id)
        values (
            new.id_user,
            'PAYMENT_EXPIRED',
            'Tagihan kedaluwarsa',
            'Tagihan ' || v_label || ' sudah kedaluwarsa. Buat tagihan baru kalau masih ingin melanjutkan.',
            new.id_payment
        );
    end if;

    return new;
end;
$$;

drop trigger if exists trg_notify_payment_status on public.payments;
create trigger trg_notify_payment_status
    after update of status on public.payments
    for each row execute function public.notify_payment_status();

-- ---------------------------------------------------------------------
-- 4. Pendaftaran event (gratis maupun berbayar)
-- ---------------------------------------------------------------------
create or replace function public.notify_event_registration()
returns trigger
language plpgsql
security definer set search_path = public
as $$
declare
    v_judul text;
begin
    if new.status <> 'REGISTERED' then
        return new;
    end if;
    if tg_op = 'UPDATE' and new.status is not distinct from old.status then
        return new;
    end if;

    select coalesce(nullif(btrim(e.judul), ''), 'event')
      into v_judul
      from public.events e
     where e.id_event = new.id_event;

    if v_judul is null then
        return new;
    end if;

    insert into public.notifications (id_user, type, title, message, reference_id)
    values (
        new.id_user,
        'EVENT_REGISTERED',
        'Pendaftaran event berhasil',
        'Kamu terdaftar di event "' || v_judul || '". Detail jadwal ada di halaman Event.',
        new.id_event
    );

    return new;
end;
$$;

drop trigger if exists trg_notify_event_registration on public.event_participants;
create trigger trg_notify_event_registration
    after insert or update on public.event_participants
    for each row execute function public.notify_event_registration();

-- ---------------------------------------------------------------------
-- 5. Hasil laporan moderasi
-- ---------------------------------------------------------------------
create or replace function public.notify_report_status()
returns trigger
language plpgsql
security definer set search_path = public
as $$
declare
    v_title   text;
    v_message text;
begin
    if new.status is not distinct from old.status then
        return new;
    end if;
    if new.status not in ('RESOLVED', 'REJECTED') then
        return new;
    end if;

    if new.status = 'RESOLVED' then
        v_title := 'Laporan ditindaklanjuti';
        v_message := 'Laporanmu sudah ditinjau dan ditindaklanjuti. Terima kasih sudah menjaga ruang aman ini.';
    else
        v_title := 'Laporan sudah ditinjau';
        v_message := 'Laporanmu sudah ditinjau. Konten yang dilaporkan dinilai belum melanggar aturan komunitas.';
    end if;

    insert into public.notifications (id_user, type, title, message, reference_id)
    values (new.id_reporter, 'REPORT_RESOLVED', v_title, v_message, new.id_report);

    return new;
end;
$$;

drop trigger if exists trg_notify_report_status on public.reports;
create trigger trg_notify_report_status
    after update of status on public.reports
    for each row execute function public.notify_report_status();
