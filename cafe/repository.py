"""Database access for Supabase PostgreSQL.

All SQL lives here. Every method returns plain Python dicts/lists with
JSON-friendly values (str dates/times, float prices) so routes can return
them directly.
"""

from datetime import date, datetime, time
from decimal import Decimal

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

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
        self.pool = ConnectionPool(
            database_url,
            min_size=1,
            max_size=5,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            open=True,
        )

    def ping(self):
        with self.pool.connection() as conn:
            conn.execute("select 1")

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
                "select id, username, name, role, active, password_hash from users where username = %s",
                [username],
            ).fetchone()

    def get_user(self, user_id):
        with self.pool.connection() as conn:
            return conn.execute(
                "select id, username, name, role, active, password_hash from users where id = %s",
                [user_id],
            ).fetchone()

    def username_taken(self, username, exclude_id=None):
        with self.pool.connection() as conn:
            row = conn.execute(
                "select 1 from users where username = %s and id is distinct from %s",
                [username, exclude_id],
            ).fetchone()
        return row is not None

    def create_user(self, username, name, password_hash, role):
        with self.pool.connection() as conn:
            row = conn.execute(
                """insert into users (username, name, password_hash, role)
                   values (%s, %s, %s, %s) returning id, username, name, role""",
                [username, name, password_hash, role],
            ).fetchone()
        return _clean(row)

    def list_employees(self):
        with self.pool.connection() as conn:
            rows = conn.execute(
                "select username, name, active, created_at from users where role = 'employee' order by username"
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

    def update_user_field(self, user_id, field, value):
        if field not in ("username", "name", "password_hash"):
            raise ValueError(f"Cannot update field {field!r}")
        with self.pool.connection() as conn:
            conn.execute(f"update users set {field} = %s where id = %s", [value, user_id])

    # -------------------------------------------------------------- menu

    MENU_COLUMNS = """
        id, category, name, description, price, image, available,
        (image_data is not null) as has_upload
    """

    def list_menu(self, include_hidden=False):
        sql = f"select {self.MENU_COLUMNS} from menu_items"
        if not include_hidden:
            sql += " where available"
        sql += " order by category, sort_order, name"
        with self.pool.connection() as conn:
            rows = conn.execute(sql).fetchall()
        return [_clean(r) for r in rows]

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
        """Update an item's price and/or availability.
        ``changes`` may contain "price" and/or "available"."""
        allowed = [k for k in ("price", "available") if k in changes]
        if not allowed:
            raise ValueError("Nothing to update")
        assignments = ", ".join(f"{k} = %s" for k in allowed)
        with self.pool.connection() as conn:
            row = conn.execute(
                f"update menu_items set {assignments} where id = %s returning {self.MENU_COLUMNS}",
                [changes[k] for k in allowed] + [item_id],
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
