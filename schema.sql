-- The Wanderer's Table - Supabase (PostgreSQL) schema
-- Run this once in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to re-run: tables are only created if missing, and menu items are only
-- inserted when the menu is empty.

-- ---------------------------------------------------------------
-- Admin accounts (the only staff login)
-- ---------------------------------------------------------------
create table if not exists users (
    id             bigint generated always as identity primary key,
    username       text not null unique,
    name           text not null,
    password_hash  text not null,
    role           text not null check (role = 'admin'),
    created_at     timestamptz not null default now()
);

-- ---------------------------------------------------------------
-- Reservations
-- start_offset / end_offset = minutes since the restaurant opens.
-- (Opening time is 10:00 AM since Update 6; it was 1:00 PM before.)
-- ---------------------------------------------------------------
create table if not exists reservations (
    id                 bigint generated always as identity primary key,
    reservation_token  text not null unique,
    reservation_type   text not null check (reservation_type in ('regular', 'event')),
    name               text not null,
    email              text not null,
    contact_number     text not null,
    number_of_guests   integer not null check (number_of_guests between 1 and 20),
    occasion           text,
    date               date not null,
    start_time         time not null,
    end_time           time not null,
    hours              numeric(4, 1) not null check (hours > 0),
    start_offset       integer not null check (start_offset >= 0 and start_offset < 720),
    end_offset         integer not null check (end_offset > start_offset and end_offset <= 720),
    projector          boolean not null default false,
    mic                boolean not null default false,
    estimated_price    numeric(10, 2) not null check (estimated_price >= 0),
    payment_method     text not null default 'GCASH',
    payment_id         text not null,
    state              text not null default 'ACTIVE'
                       check (state in ('ACTIVE', 'COMPLETED', 'CANCELLED')),
    created_at         timestamptz not null default now()
);

create index if not exists reservations_date_state_idx on reservations (date, state);

-- ---------------------------------------------------------------
-- Menu
-- ---------------------------------------------------------------
create table if not exists menu_items (
    id           bigint generated always as identity primary key,
    category     text not null,
    name         text not null,
    description  text not null default '',
    price        numeric(10, 2) not null check (price >= 0),
    image        text not null,
    sort_order   integer not null default 0
);

-- ---------------------------------------------------------------
-- Lock the tables away from Supabase's public REST API.
-- The Flask app connects as the database owner, which bypasses RLS,
-- so the app keeps working while anonymous API keys see nothing.
-- ---------------------------------------------------------------
alter table users        enable row level security;
alter table reservations enable row level security;
alter table menu_items   enable row level security;

-- ---------------------------------------------------------------
-- Starter menu (edit prices/descriptions to match the real menu)
-- ---------------------------------------------------------------
insert into menu_items (category, name, description, price, image, sort_order)
select * from (values
    ('Starters', 'Burrata & Heirloom Tomato', 'Creamy burrata, heirloom tomatoes, basil oil and toasted pine nuts.', 420.00, 'images/resto/menu/burrata.jpg', 1),
    ('Starters', 'Beef Carpaccio', 'Thinly sliced beef tenderloin, shaved parmesan, capers and lemon.', 480.00, 'images/resto/menu/carpaccio.jpg', 2),
    ('Starters', 'Seared Scallops', 'Pan-seared scallops with brown butter and herb crumb.', 560.00, 'images/resto/menu/scallops.jpg', 3),
    ('Mains', 'Grilled Steak', 'Char-grilled beef, cooked to your liking, with garden greens and red wine jus.', 1450.00, 'images/resto/menu/steak.jpg', 1),
    ('Mains', 'Catch of the Day', 'Pan-seared fish fillet, olive oil, charred onions and wild rocket.', 890.00, 'images/resto/menu/fish.jpg', 2),
    ('Mains', 'Wild Mushroom Risotto', 'Slow-cooked grains, roasted mushrooms, parmesan and fresh herbs.', 680.00, 'images/resto/menu/risotto.jpg', 3),
    ('Desserts', 'Chocolate Soufflé', 'Warm dark chocolate soufflé with vanilla ice cream.', 360.00, 'images/resto/menu/souffle.jpg', 1),
    ('Desserts', 'Crème Brûlée', 'Classic vanilla custard with a caramelized sugar crust.', 320.00, 'images/resto/menu/creme-brulee.jpg', 2),
    ('Desserts', 'Panna Cotta', 'Silky vanilla panna cotta with seasonal fruit compote.', 300.00, 'images/resto/menu/panna-cotta.jpg', 3),
    ('Drinks', 'House Red Wine', 'A glass of our sommelier''s red of the week.', 280.00, 'images/resto/menu/red-wine.jpg', 1),
    ('Drinks', 'Classic Negroni', 'Gin, sweet vermouth and bitter aperitivo with an orange twist.', 350.00, 'images/resto/menu/negroni.jpg', 2),
    ('Drinks', 'Sparkling Orange Spritz', 'Non-alcoholic: fresh orange, sparkling water and a hint of rosemary.', 220.00, 'images/resto/menu/spritz.jpg', 3)
) as v(category, name, description, price, image, sort_order)
where not exists (select 1 from menu_items);

-- ---------------------------------------------------------------
-- Update 2: deactivate employees instead of deleting them,
-- and let the admin add menu items with uploaded photos.
-- (Safe to run on a database created with the earlier version.)
-- ---------------------------------------------------------------
alter table users      add column if not exists active     boolean not null default true;
alter table menu_items add column if not exists available  boolean not null default true;
alter table menu_items add column if not exists image_data bytea;
alter table menu_items add column if not exists image_type text;
alter table menu_items alter column image drop not null;

-- ---------------------------------------------------------------
-- Update 3: menu categories are their own list, so the admin can
-- add a category before it has any items. Each item's category must
-- be one from this list. (Safe to run on an existing database.)
-- ---------------------------------------------------------------
create table if not exists menu_categories (
    id          bigint generated always as identity primary key,
    name        text not null unique check (char_length(name) between 2 and 40),
    sort_order  integer not null default 0,
    created_at  timestamptz not null default now()
);
-- "Coffee" and "coffee" count as the same category
create unique index if not exists menu_categories_name_lower_idx on menu_categories (lower(name));
alter table menu_categories enable row level security;

-- Add every category already used by menu items (alphabetical, like before)
insert into menu_categories (name, sort_order)
select category, row_number() over (order by category)
from (select distinct category from menu_items) existing
where not exists (select 1 from menu_categories c where lower(c.name) = lower(existing.category));

-- Items must use a listed category; renaming a category updates its items
do $$
begin
    if not exists (select 1 from pg_constraint where conname = 'menu_items_category_fkey') then
        alter table menu_items
            add constraint menu_items_category_fkey
            foreign key (category) references menu_categories (name) on update cascade;
    end if;
end $$;

-- ---------------------------------------------------------------
-- Update 4: staff email addresses and "Forgot password" links.
-- Each reset link is stored only as a SHA-256 hash, works once, and
-- expires after 30 minutes. (Safe to run on an existing database.)
-- ---------------------------------------------------------------
alter table users add column if not exists email text;
create unique index if not exists users_email_lower_idx on users (lower(email));

create table if not exists password_resets (
    id          bigint generated always as identity primary key,
    user_id     bigint not null references users (id) on delete cascade,
    token_hash  text not null unique,
    expires_at  timestamptz not null,
    used_at     timestamptz,
    created_at  timestamptz not null default now()
);
create index if not exists password_resets_user_idx on password_resets (user_id, created_at);
alter table password_resets enable row level security;

-- ---------------------------------------------------------------
-- Update 5: admin-only staff, and the admin confirms GCash payments.
-- Customers pay a 50% downpayment by GCash QR; the admin checks the
-- GCash app and records the amount that actually arrived.
-- (Safe to run on an existing database.)
-- ---------------------------------------------------------------
delete from users where role <> 'admin';   -- employee accounts are no longer used
alter table users drop constraint if exists users_role_check;
alter table users add constraint users_role_check check (role = 'admin');

alter table reservations add column if not exists amount_paid numeric(10, 2) check (amount_paid >= 0);
alter table reservations add column if not exists payment_verified_at timestamptz;
alter table reservations add column if not exists payment_verified_by text;

-- ---------------------------------------------------------------
-- Update 6: restaurant hours 10:00 AM - 11:00 PM.
-- Offsets now count minutes from 10:00 AM instead of 1:00 PM, so
-- existing bookings are recalculated from their start time, and the
-- old 1 PM - 1 AM limits are dropped (the app checks the new hours).
-- (Safe to re-run: offsets are recomputed from start_time each time.)
-- ---------------------------------------------------------------
do $$
declare c record;
begin
    for c in select conname from pg_constraint
             where conrelid = 'reservations'::regclass and contype = 'c'
               and pg_get_constraintdef(oid) ~ '(start|end)_offset'
    loop
        execute format('alter table reservations drop constraint %I', c.conname);
    end loop;
end $$;

update reservations
set start_offset = new_start,
    end_offset   = new_start + (end_offset - start_offset)
from (
    select id as rid,
           ((extract(hour from start_time) * 60 + extract(minute from start_time))::int - 600 + 1440) % 1440 as new_start
    from reservations
) recalculated
where id = recalculated.rid and start_offset <> new_start;

alter table reservations add constraint reservations_offsets_check
    check (start_offset >= 0 and end_offset > start_offset);

-- ---------------------------------------------------------------
-- Update 7: book by tables and chairs.
-- 10 tables, 4 chairs included per table, up to 2 additional chairs
-- each. Regular bookings take 1-2 tables; events (whole restaurant)
-- up to 10 tables and 50 guests. Projector/speaker add-ons are gone:
-- the old projector/mic columns stay but are no longer used.
-- (Safe to run on an existing database.)
-- ---------------------------------------------------------------
alter table reservations add column if not exists tables integer not null default 1;
alter table reservations add column if not exists extra_chairs integer not null default 0;

do $$
declare c record;
begin
    -- replace the old 1-20 guest limit and any earlier version of these checks
    for c in select conname from pg_constraint
             where conrelid = 'reservations'::regclass and contype = 'c'
               and pg_get_constraintdef(oid) ~ '(number_of_guests|tables|extra_chairs)'
    loop
        execute format('alter table reservations drop constraint %I', c.conname);
    end loop;
end $$;

alter table reservations add constraint reservations_guests_check
    check (number_of_guests between 1 and 60);
alter table reservations add constraint reservations_tables_check
    check (tables between 1 and 10);
alter table reservations add constraint reservations_extra_chairs_check
    check (extra_chairs between 0 and 20);
