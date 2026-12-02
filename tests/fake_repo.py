"""In-memory stand-in for PostgresRepository, used only by the tests."""

import copy
from datetime import datetime, timedelta, timezone

PUBLIC_RES_FIELDS = (
    "reservation_token", "reservation_type", "name", "email", "contact_number",
    "number_of_guests", "occasion", "date", "start_time", "end_time", "hours",
    "projector", "mic", "estimated_price", "payment_method", "payment_id", "state",
    "created_at",
)


class FakeRepository:
    def __init__(self):
        self.users = {}
        self.reservations = []
        self.menu = [
            {"id": 1, "category": "Coffee", "name": "Latte", "description": "Milky",
             "price": 140.0, "image": "images/Latte.jpg", "available": True, "has_upload": False},
        ]
        self.menu_images = {}
        self.categories = [{"id": 1, "name": "Coffee", "sort_order": 1},
                           {"id": 2, "name": "Pastries", "sort_order": 2}]
        self._next_user_id = 1
        self.resets = []  # {"user_id", "token_hash", "expires_at", "used", "created_at"}

    def ping(self):
        return True

    # reservations
    def _public(self, r):
        return {k: copy.deepcopy(r[k]) for k in PUBLIC_RES_FIELDS}

    def list_reservations(self, view=None, search=None):
        rows = self.reservations
        if view == "active":
            rows = [r for r in rows if r["state"] == "ACTIVE"]
        elif view == "history":
            rows = [r for r in rows if r["state"] != "ACTIVE"]
        if search:
            s = search.lower()
            rows = [r for r in rows if s in r["name"].lower() or s in r["reservation_token"].lower() or s in r["date"]]
        return [self._public(r) for r in rows]

    def get_reservation(self, token):
        for r in self.reservations:
            if r["reservation_token"] == token:
                return self._public(r)
        return None

    def find_overlapping(self, res_date, start_offset, end_offset, conn=None):
        return [
            {"reservation_type": r["reservation_type"], "number_of_guests": r["number_of_guests"]}
            for r in self.reservations
            if r["date"] == res_date and r["state"] == "ACTIVE"
            and r["start_offset"] < end_offset and r["end_offset"] > start_offset
        ]

    def create_reservation(self, data, check_conflict):
        problem = check_conflict(self.find_overlapping(data["date"], data["start_offset"], data["end_offset"]))
        if problem:
            return None, problem
        row = dict(data, state="ACTIVE", created_at=datetime.now(timezone.utc).isoformat())
        self.reservations.append(row)
        return self._public(row), None

    def set_reservation_state(self, token, new_state):
        for r in self.reservations:
            if r["reservation_token"] == token:
                if r["state"] != "ACTIVE":
                    return None, "not_active"
                r["state"] = new_state
                return self._public(r), None
        return None, "not_found"

    # users
    def get_user_by_username(self, username):
        return next((dict(u) for u in self.users.values() if u["username"] == username), None)

    def get_user(self, user_id):
        u = self.users.get(user_id)
        return dict(u) if u else None

    def username_taken(self, username, exclude_id=None):
        return any(u["username"] == username and u["id"] != exclude_id for u in self.users.values())

    def get_user_by_email(self, email):
        return next((dict(u) for u in self.users.values()
                     if u.get("email") and u["email"].lower() == email.lower()), None)

    def email_taken(self, email, exclude_id=None):
        return any(u.get("email") and u["email"].lower() == email.lower() and u["id"] != exclude_id
                   for u in self.users.values())

    def create_user(self, username, name, password_hash, role, email=None):
        uid = self._next_user_id
        self._next_user_id += 1
        self.users[uid] = {"id": uid, "username": username, "name": name, "email": email,
                           "password_hash": password_hash, "role": role, "active": True}
        return {"id": uid, "username": username, "name": name, "email": email, "role": role}

    def list_employees(self):
        return [{"username": u["username"], "name": u["name"], "email": u.get("email"), "active": u["active"]}
                for u in self.users.values() if u["role"] == "employee"]

    def set_employee_email(self, username, email):
        for u in self.users.values():
            if u["username"] == username and u["role"] == "employee":
                u["email"] = email
                return {"username": username, "name": u["name"], "email": email, "active": u["active"]}
        return None

    # password resets
    def _now(self):
        return datetime.now(timezone.utc)

    def _valid_reset(self, token_hash):
        for r in self.resets:
            if (r["token_hash"] == token_hash and not r["used"] and r["expires_at"] > self._now()
                    and self.users[r["user_id"]]["active"]):
                return r
        return None

    def create_password_reset(self, user_id, token_hash, lifetime_minutes, cooldown_seconds):
        cutoff = self._now() - timedelta(seconds=cooldown_seconds)
        if any(r["user_id"] == user_id and r["created_at"] > cutoff for r in self.resets):
            return False
        self.resets.append({"user_id": user_id, "token_hash": token_hash, "used": False,
                            "created_at": self._now(),
                            "expires_at": self._now() + timedelta(minutes=lifetime_minutes)})
        return True

    def get_password_reset_user(self, token_hash):
        r = self._valid_reset(token_hash)
        return self.users[r["user_id"]]["username"] if r else None

    def use_password_reset(self, token_hash, password_hash):
        r = self._valid_reset(token_hash)
        if r is None:
            return False
        self.users[r["user_id"]]["password_hash"] = password_hash
        for other in self.resets:
            if other["user_id"] == r["user_id"]:
                other["used"] = True
        return True

    def set_employee_active(self, username, active):
        for u in self.users.values():
            if u["username"] == username and u["role"] == "employee":
                u["active"] = active
                return {"username": u["username"], "name": u["name"], "active": active}
        return None

    def set_employee_password(self, username, password_hash):
        for u in self.users.values():
            if u["username"] == username and u["role"] == "employee":
                u["password_hash"] = password_hash
                return True
        return False

    def update_user_field(self, user_id, field, value):
        self.users[user_id][field] = value

    def list_menu(self, include_hidden=False):
        order = {c["name"]: c["sort_order"] for c in self.categories}
        items = [m for m in self.menu if include_hidden or m["available"]]
        return copy.deepcopy(sorted(items, key=lambda m: (order[m["category"]], m["id"])))

    def list_categories(self):
        out = []
        for c in sorted(self.categories, key=lambda c: c["sort_order"]):
            items = [m for m in self.menu if m["category"] == c["name"]]
            out.append(dict(c, item_count=len(items), shown_count=sum(m["available"] for m in items)))
        return out

    def find_category(self, name):
        return next((c["name"] for c in self.categories if c["name"].lower() == name.lower()), None)

    def rename_category(self, category_id, new_name):
        cat = next((c for c in self.categories if c["id"] == category_id), None)
        if cat is None:
            return None, "not_found"
        if any(c["name"].lower() == new_name.lower() and c["id"] != category_id for c in self.categories):
            return None, "duplicate"
        for m in self.menu:                       # like ON UPDATE CASCADE
            if m["category"] == cat["name"]:
                m["category"] = new_name
        cat["name"] = new_name
        return dict(cat), None

    def reorder_categories(self, ordered_ids):
        existing = {c["id"] for c in self.categories}
        if set(ordered_ids) != existing or len(ordered_ids) != len(existing):
            return False
        for position, cid in enumerate(ordered_ids, start=1):
            next(c for c in self.categories if c["id"] == cid)["sort_order"] = position
        return True

    def create_category(self, name):
        if self.find_category(name):
            return None
        c = {"id": len(self.categories) + 1, "name": name,
             "sort_order": max((c["sort_order"] for c in self.categories), default=0) + 1}
        self.categories.append(c)
        return dict(c, item_count=0, shown_count=0)

    def create_menu_item(self, category, name, description, price, image_data, image_type):
        item = {"id": len(self.menu) + 1, "category": category, "name": name,
                "description": description, "price": price, "image": None,
                "available": True, "has_upload": True}
        self.menu.append(item)
        self.menu_images[item["id"]] = (image_data, image_type)
        return copy.deepcopy(item)

    def update_menu_item(self, item_id, changes):
        for m in self.menu:
            if m["id"] == item_id:
                m.update({k: v for k, v in changes.items() if k in ("name", "category", "description", "price", "available")})
                return copy.deepcopy(m)
        return None

    def set_menu_item_photo(self, item_id, image_data, image_type):
        for m in self.menu:
            if m["id"] == item_id:
                m["has_upload"] = True
                self.menu_images[item_id] = (image_data, image_type)
                return copy.deepcopy(m)
        return None

    def get_menu_image(self, item_id):
        return self.menu_images.get(item_id)
