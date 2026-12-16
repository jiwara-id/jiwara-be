-- =====================================================================
-- MIGRASI: Profil dari Google OAuth
-- Jalankan sekali di Supabase Dashboard > SQL Editor.
-- Aman dijalankan ulang (create or replace function).
--
-- Google mengirim metadata full_name, name, dan avatar_url, sedangkan
-- pendaftaran lewat email memakai nama_lengkap dan username. Versi lama
-- fungsi ini hanya membaca dua field terakhir sehingga user Google
-- tersimpan sebagai "Pengguna Baru" dengan username user_<uuid> dan
-- tanpa foto profil.
-- =====================================================================

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = public
as $$
declare
    meta        jsonb := coalesce(new.raw_user_meta_data, '{}'::jsonb);
    v_nama      text;
    v_avatar    text;
    v_base      text;
    v_username  text;
begin
    -- Nama: jalur email dulu, lalu field yang dikirim Google.
    v_nama := nullif(
        btrim(coalesce(
            meta ->> 'nama_lengkap',
            meta ->> 'full_name',
            meta ->> 'name',
            ''
        )),
        ''
    );

    v_avatar := nullif(btrim(coalesce(meta ->> 'avatar_url', '')), '');

    -- Username pilihan sendiri (jalur email) dipertahankan kalau valid.
    v_base := nullif(
        lower(regexp_replace(coalesce(meta ->> 'username', ''), '[^a-zA-Z0-9_.]', '', 'g')),
        ''
    );

    if v_base is not null and length(v_base) >= 3 then
        v_username := left(v_base, 50);
    else
        -- Jalur Google: turunkan dari prefix email, beri akhiran UUID.
        v_base := lower(regexp_replace(
            split_part(coalesce(new.email, ''), '@', 1),
            '[^a-zA-Z0-9_.]',
            '',
            'g'
        ));
        v_base := left(v_base, 24);

        if length(v_base) >= 3 then
            v_username := v_base || '_' || substr(new.id::text, 1, 4);
        else
            v_username := 'user_' || substr(new.id::text, 1, 8);
        end if;
    end if;

    if exists (select 1 from public.profiles where username = v_username) then
        v_username := 'user_' || substr(new.id::text, 1, 8);
    end if;

    if exists (select 1 from public.profiles where username = v_username) then
        v_username := 'user_' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 12);
    end if;

    insert into public.profiles (id_user, nama_lengkap, username, role, foto_profil)
    values (
        new.id,
        coalesce(left(v_nama, 100), 'Pengguna Baru'),
        v_username,
        -- Role PSYCHOLOGIST diberikan setelah pengajuan diverifikasi admin.
        'USER',
        case when v_avatar like 'https://%' then left(v_avatar, 255) end
    );

    return new;
end;
$$;

comment on function public.handle_new_user() is
    'Membuat profil dari metadata auth (email atau Google OAuth)';
