"""In-memory stand-in for PostgresRepository, used only by the tests."""

import copy
from datetime import datetime, timezone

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
        self._next_user_id = 1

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

    def create_user(self, username, name, password_hash, role):
        uid = self._next_user_id
        self._next_user_id += 1
        self.users[uid] = {"id": uid, "username": username, "name": name,
                           "password_hash": password_hash, "role": role, "active": True}
        return {"id": uid, "username": username, "name": name, "role": role}

    def list_employees(self):
        return [{"username": u["username"], "name": u["name"], "active": u["active"]}
                for u in self.users.values() if u["role"] == "employee"]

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
        return copy.deepcopy([m for m in self.menu if include_hidden or m["available"]])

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
                m.update({k: v for k, v in changes.items() if k in ("price", "available")})
                return copy.deepcopy(m)
        return None

    def get_menu_image(self, item_id):
        return self.menu_images.get(item_id)
