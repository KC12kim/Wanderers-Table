-- The Malvar Bat Cave Cafe - Supabase (PostgreSQL) schema
-- Run this once in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.
-- Safe to re-run: tables are only created if missing, and menu items are only
-- inserted when the menu is empty.

-- ---------------------------------------------------------------
-- Staff accounts (admins and employees share one table)
-- ---------------------------------------------------------------
create table if not exists users (
    id             bigint generated always as identity primary key,
    username       text not null unique,
    name           text not null,
    password_hash  text not null,
    role           text not null check (role in ('admin', 'employee')),
    created_at     timestamptz not null default now()
);

-- ---------------------------------------------------------------
-- Reservations
-- start_offset / end_offset = minutes since the cafe opens (1:00 PM).
-- They make overlap checks correct across midnight (cafe closes 1:00 AM).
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
    ('Coffee',   'Cappuccino',        'Espresso with steamed milk and a thick layer of foam.',      140.00, 'images/Cappucinno.png',    1),
    ('Coffee',   'Cafe Latte',        'Smooth espresso with steamed milk.',                         140.00, 'images/Latte.jpg',         2),
    ('Coffee',   'Iced Americano',    'Espresso over ice and cold water.',                          120.00, 'images/IcedAmericano.png', 3),
    ('Coffee',   'Hot Chocolate',     'Rich cocoa with steamed milk.',                              130.00, 'images/HotChocolate.png',  4),
    ('Pastries', 'Butter Croissant',  'Flaky, buttery, baked fresh daily.',                          95.00, 'images/Croissant.jpg',     1),
    ('Pastries', 'Cinnamon Roll',     'Soft roll with cinnamon sugar and glaze.',                    95.00, 'images/Cinnamon.png',      2),
    ('Pastries', 'Chocolate Cake',    'Moist chocolate cake slice.',                                135.00, 'images/ChocolateCake.png', 3),
    ('Pastries', 'Red Velvet Cake',   'Red velvet slice with cream cheese frosting.',               135.00, 'images/RedVelvet.png',     4),
    ('Snacks',   'Nachos',            'Tortilla chips with cheese sauce and toppings.',             150.00, 'images/Nachos.jpg',        1),
    ('Snacks',   'Criss-Cut Fries',   'Seasoned waffle-cut fries.',                                 120.00, 'images/CrissCutFries.jpg', 2),
    ('Snacks',   'Clubhouse Sandwich','Triple-decker sandwich served with chips.',                  160.00, 'images/Sandwich.jpg',      3),
    ('Snacks',   'Charcuterie Board', 'Cold cuts, cheeses and crackers to share.',                  350.00, 'images/Charcutterie.jpg',  4)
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
