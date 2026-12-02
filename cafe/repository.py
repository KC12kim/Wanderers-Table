"""Database access for Supabase PostgreSQL.

All SQL lives here. Every method returns plain Python dicts/lists with
JSON-friendly values (str dates/times, float prices) so routes can return
them directly.
"""

import os
from datetime import date, datetime, time
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

RESERVATION_COLUMNS = """
    reservation_token, reservation_type, name, email, contact_number,
    number_of_guests, occasion, date, start_time, end_time, hours,
    projector, mic, estimated_price, payment_method, payment_id, state,
    created_at
"""


def _clean(row):
    """Convert DB types into JSON-friendly values."""
    if row is None:
        return None
    out = {}
    for key, value in row.items():
        if isinstance(value, Decimal):
            value = float(value)
        elif isinstance(value, datetime):
            value = value.isoformat()
        elif isinstance(value, date):
            value = value.isoformat()
        elif isinstance(value, time):
            value = value.strftime("%H:%M")
        out[key] = value
    return out


class PostgresRepository:
    def __init__(self, database_url):
        # prepare_threshold=None: Supabase's connection pooler does not
        # support server-side prepared statements.
        self.database_url = database_url
        self._pool = None
        self._pool_pid = None

    @property
    def pool(self):
        # Open the pool lazily, once per process. If gunicorn forks workers
        # after the app is created (e.g. --preload), a pool opened in the
        # parent would share SSL connections between processes and break
        # ("SSL error: decryption failed or bad record mac").
        if self._pool is None or self._pool_pid != os.getpid():
            self._pool = ConnectionPool(
                self.database_url,
                min_size=1,
                max_size=5,
                kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 10},
                open=True,
            )
            self._pool_pid = os.getpid()
        return self._pool

    def ping(self):
        try:
            with self.pool.connection(timeout=5) as conn:
                conn.execute("select 1")
        except PoolTimeout:
            # The pool only says "timed out". Connect once directly so the
            # real reason (bad password, network, etc.) shows up in the logs.
            with psycopg.connect(self.database_url, connect_timeout=10, prepare_threshold=None) as conn:
                conn.execute("select 1")
            raise

    # ------------------------------------------------------ reservations

    def list_reservations(self, view=None, search=None):
        sql = f"select {RESERVATION_COLUMNS} from reservations where true"
        params = []
        if view == "active":
            sql += " and state = 'ACTIVE'"
        elif view == "history":
            sql += " and state in ('COMPLETED', 'CANCELLED')"
        if search:
            sql += (" and (name ilike %s or reservation_token ilike %s"
                    " or to_char(date, 'YYYY-MM-DD') like %s)")
            like = f"%{search}%"
            params += [like, like, like]
        sql += " order by date, start_offset" if view == "active" else " order by date desc, start_offset desc"
        with self.pool.connection() as conn:
            return [_clean(r) for r in conn.execute(sql, params).fetchall()]

    def get_reservation(self, token):
        with self.pool.connection() as conn:
            row = conn.execute(
                f"select {RESERVATION_COLUMNS} from reservations where reservation_token = %s",
                [token],
            ).fetchone()
        return _clean(row)

    def find_overlapping(self, res_date, start_offset, end_offset, conn=None):
        sql = """
            select reservation_type, number_of_guests from reservations
            where date = %s and state = 'ACTIVE'
              and start_offset < %s and end_offset > %s
        """
        params = [res_date, end_offset, start_offset]
        if conn is not None:
            return conn.execute(sql, params).fetchall()
        with self.pool.connection() as c:
            return c.execute(sql, params).fetchall()

    def create_reservation(self, data, check_conflict):
        """Insert a reservation atomically.

        A per-date advisory lock makes the overlap check + insert safe when
        two customers book the same night at the same time.
        ``check_conflict(overlapping_rows)`` returns an error message or None;
        if it returns a message, nothing is inserted and the message is returned.
        """
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("select pg_advisory_xact_lock(hashtext(%s))", [data["date"]])
                overlapping = self.find_overlapping(
                    data["date"], data["start_offset"], data["end_offset"], conn=conn)
                problem = check_conflict(overlapping)
                if problem:
                    return None, problem
                row = conn.execute(
                    f"""
                    insert into reservations (
                        reservation_token, reservation_type, name, email, contact_number,
                        number_of_guests, occasion, date, start_time, end_time, hours,
                        start_offset, end_offset, projector, mic, estimated_price,
                        payment_method, payment_id
                    ) values (
                        %(reservation_token)s, %(reservation_type)s, %(name)s, %(email)s,
                        %(contact_number)s, %(number_of_guests)s, %(occasion)s, %(date)s,
                        %(start_time)s, %(end_time)s, %(hours)s, %(start_offset)s,
                        %(end_offset)s, %(projector)s, %(mic)s, %(estimated_price)s,
                        %(payment_method)s, %(payment_id)s
                    )
                    returning {RESERVATION_COLUMNS}
                    """,
                    data,
                ).fetchone()
        return _clean(row), None

    def set_reservation_state(self, token, new_state):
        """Move an ACTIVE reservation to COMPLETED/CANCELLED.

        Returns (row, error) where error is 'not_found' or 'not_active'.
        """
        with self.pool.connection() as conn:
            row = conn.execute(
                f"""update reservations set state = %s
                    where reservation_token = %s and state = 'ACTIVE'
                    returning {RESERVATION_COLUMNS}""",
                [new_state, token],
            ).fetchone()
            if row:
                return _clean(row), None
            exists = conn.execute(
                "select 1 from reservations where reservation_token = %s", [token]
            ).fetchone()
        return None, ("not_active" if exists else "not_found")

    # ------------------------------------------------------------- users

    def get_user_by_username(self, username):
        with self.pool.connection() as conn:
            return conn.execute(
                "select id, username, name, email, role, active, password_hash from users where username = %s",
                [username],
            ).fetchone()

    def get_user(self, user_id):
        with self.pool.connection() as conn:
            return conn.execute(
                "select id, username, name, email, role, active, password_hash from users where id = %s",
                [user_id],
            ).fetchone()

    def username_taken(self, username, exclude_id=None):
        with self.pool.connection() as conn:
            row = conn.execute(
                "select 1 from users where username = %s and id is distinct from %s",
                [username, exclude_id],
            ).fetchone()
        return row is not None

    def get_user_by_email(self, email):
        with self.pool.connection() as conn:
            return conn.execute(
                """select id, username, name, email, role, active, password_hash
                   from users where lower(email) = lower(%s)""",
                [email],
            ).fetchone()

    def email_taken(self, email, exclude_id=None):
        with self.pool.connection() as conn:
            row = conn.execute(
                "select 1 from users where lower(email) = lower(%s) and id is distinct from %s",
                [email, exclude_id],
            ).fetchone()
        return row is not None

    def create_user(self, username, name, password_hash, role, email=None):
        with self.pool.connection() as conn:
            row = conn.execute(
                """insert into users (username, name, email, password_hash, role)
                   values (%s, %s, %s, %s, %s) returning id, username, name, email, role""",
                [username, name, email, password_hash, role],
            ).fetchone()
        return _clean(row)

    def list_employees(self):
        with self.pool.connection() as conn:
            rows = conn.execute(
                "select username, name, email, active, created_at from users where role = 'employee' order by username"
            ).fetchall()
        return [_clean(r) for r in rows]

    def set_employee_active(self, username, active):
        """Deactivate/reactivate an employee. Accounts are never deleted."""
        with self.pool.connection() as conn:
            row = conn.execute(
                """update users set active = %s where username = %s and role = 'employee'
                   returning username, name, active""",
                [active, username],
            ).fetchone()
        return _clean(row)

    def set_employee_password(self, username, password_hash):
        with self.pool.connection() as conn:
            cur = conn.execute(
                "update users set password_hash = %s where username = %s and role = 'employee'",
                [password_hash, username],
            )
        return cur.rowcount > 0

    def set_employee_email(self, username, email):
        with self.pool.connection() as conn:
            row = conn.execute(
                """update users set email = %s where username = %s and role = 'employee'
                   returning username, name, email, active""",
                [email, username],
            ).fetchone()
        return _clean(row)

    def update_user_field(self, user_id, field, value):
        if field not in ("username", "name", "email", "password_hash"):
            raise ValueError(f"Cannot update field {field!r}")
        with self.pool.connection() as conn:
            conn.execute(f"update users set {field} = %s where id = %s", [value, user_id])

    # --------------------------------------------------- password resets

    def create_password_reset(self, user_id, token_hash, lifetime_minutes, cooldown_seconds):
        """Store a reset token (its hash). Returns False without storing it if
        one was already issued for this user in the last ``cooldown_seconds``."""
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("select 1 from users where id = %s for update", [user_id])
                recent = conn.execute(
                    """select 1 from password_resets
                       where user_id = %s and created_at > now() - make_interval(secs => %s)""",
                    [user_id, cooldown_seconds],
                ).fetchone()
                if recent:
                    return False
                conn.execute(
                    """insert into password_resets (user_id, token_hash, expires_at)
                       values (%s, %s, now() + make_interval(mins => %s))""",
                    [user_id, token_hash, lifetime_minutes],
                )
        return True

    def get_password_reset_user(self, token_hash):
        """The username a valid (unused, unexpired) reset token belongs to, or None."""
        with self.pool.connection() as conn:
            row = conn.execute(
                """select u.username from password_resets r join users u on u.id = r.user_id
                   where r.token_hash = %s and r.used_at is null and r.expires_at > now() and u.active""",
                [token_hash],
            ).fetchone()
        return row["username"] if row else None

    def use_password_reset(self, token_hash, password_hash):
        """Set a new password with a valid reset token. Every outstanding token
        for that user is used up. Returns False if the token is not valid."""
        with self.pool.connection() as conn:
            with conn.transaction():
                row = conn.execute(
                    """select r.user_id from password_resets r join users u on u.id = r.user_id
                       where r.token_hash = %s and r.used_at is null and r.expires_at > now() and u.active
                       for update of r""",
                    [token_hash],
                ).fetchone()
                if row is None:
                    return False
                conn.execute("update users set password_hash = %s where id = %s",
                             [password_hash, row["user_id"]])
                conn.execute("update password_resets set used_at = now() where user_id = %s and used_at is null",
                             [row["user_id"]])
        return True

    # -------------------------------------------------------------- menu

    MENU_COLUMNS = """
        id, category, name, description, price, image, available,
        (image_data is not null) as has_upload
    """

    def list_menu(self, include_hidden=False):
        """Menu items grouped by category, in the categories' order."""
        sql = """select m.id, m.category, m.name, m.description, m.price, m.image, m.available,
                        (m.image_data is not null) as has_upload
                 from menu_items m
                  join menu_categories c on c.name = m.category"""
        if not include_hidden:
            sql += " where m.available"
        sql += " order by c.sort_order, c.name, m.sort_order, m.name"
        with self.pool.connection() as conn:
            rows = conn.execute(sql).fetchall()
        return [_clean(r) for r in rows]

    # ---------------------------------------------------------- categories

    def list_categories(self):
        with self.pool.connection() as conn:
            rows = conn.execute(
                """select c.id, c.name, c.sort_order,
                          count(m.id) as item_count,
                          count(m.id) filter (where m.available) as shown_count
                   from menu_categories c
                   left join menu_items m on m.category = c.name
                   group by c.id
                   order by c.sort_order, c.name"""
            ).fetchall()
        return [_clean(r) for r in rows]

    def find_category(self, name):
        """The stored spelling of a category (case-insensitive match), or None."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "select name from menu_categories where lower(name) = lower(%s)", [name]
            ).fetchone()
        return row["name"] if row else None

    def rename_category(self, category_id, new_name):
        """Rename a category. Its items follow automatically (ON UPDATE CASCADE).
        Returns (category, None) or (None, "not_found" | "duplicate")."""
        with self.pool.connection() as conn:
            with conn.transaction():
                taken = conn.execute(
                    "select 1 from menu_categories where lower(name) = lower(%s) and id <> %s",
                    [new_name, category_id],
                ).fetchone()
                if taken:
                    return None, "duplicate"
                row = conn.execute(
                    "update menu_categories set name = %s where id = %s returning id, name, sort_order",
                    [new_name, category_id],
                ).fetchone()
        if row is None:
            return None, "not_found"
        return _clean(row), None

    def reorder_categories(self, ordered_ids):
        """Set the display order. ``ordered_ids`` must list every category id once.
        Returns False (and changes nothing) if it doesn't."""
        with self.pool.connection() as conn:
            with conn.transaction():
                existing = {r["id"] for r in conn.execute("select id from menu_categories").fetchall()}
                if set(ordered_ids) != existing or len(ordered_ids) != len(existing):
                    return False
                conn.execute(
                    """update menu_categories c set sort_order = v.position
                       from unnest(%s::bigint[]) with ordinality as v(id, position)
                       where c.id = v.id""",
                    [list(ordered_ids)],
                )
        return True

    def create_category(self, name):
        """Add a category at the end of the list. Returns None if it already exists."""
        with self.pool.connection() as conn:
            row = conn.execute(
                """insert into menu_categories (name, sort_order)
                   select %s, coalesce((select max(sort_order) from menu_categories), 0) + 1
                   where not exists (select 1 from menu_categories where lower(name) = lower(%s))
                   returning id, name, sort_order""",
                [name, name],
            ).fetchone()
        if row is None:
            return None
        return dict(_clean(row), item_count=0, shown_count=0)

    def create_menu_item(self, category, name, description, price, image_data, image_type):
        with self.pool.connection() as conn:
            row = conn.execute(
                f"""insert into menu_items
                        (category, name, description, price, image_data, image_type, sort_order)
                    values (%s, %s, %s, %s, %s, %s,
                        coalesce((select max(sort_order) from menu_items where category = %s), 0) + 1)
                    returning {self.MENU_COLUMNS}""",
                [category, name, description, price, image_data, image_type, category],
            ).fetchone()
        return _clean(row)

    def update_menu_item(self, item_id, changes):
        """Update an item. ``changes`` may contain any of
        "name", "category", "description", "price", "available"."""
        allowed = [k for k in ("name", "category", "description", "price", "available") if k in changes]
        if not allowed:
            raise ValueError("Nothing to update")
        assignments = ", ".join(f"{k} = %s" for k in allowed)
        with self.pool.connection() as conn:
            row = conn.execute(
                f"update menu_items set {assignments} where id = %s returning {self.MENU_COLUMNS}",
                [changes[k] for k in allowed] + [item_id],
            ).fetchone()
        return _clean(row)

    def set_menu_item_photo(self, item_id, image_data, image_type):
        with self.pool.connection() as conn:
            row = conn.execute(
                f"""update menu_items set image_data = %s, image_type = %s
                    where id = %s returning {self.MENU_COLUMNS}""",
                [image_data, image_type, item_id],
            ).fetchone()
        return _clean(row)

    def get_menu_image(self, item_id):
        """Return (bytes, mime_type) for an uploaded menu photo, or None."""
        with self.pool.connection() as conn:
            row = conn.execute(
                "select image_data, image_type from menu_items where id = %s and image_data is not null",
                [item_id],
            ).fetchone()
        return (bytes(row["image_data"]), row["image_type"]) if row else None
