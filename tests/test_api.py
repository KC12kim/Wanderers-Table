"""API tests: every route and status code the rubric asks for."""

from datetime import timedelta

from conftest import login

from cafe.booking import now_manila


def future_date(days=3):
    return (now_manila().date() + timedelta(days=days)).isoformat()


def reservation(**overrides):
    body = {
        "reservation_type": "regular",
        "name": "Maria Santos",
        "email": "maria@example.com",
        "contact_number": "09181234567",
        "number_of_guests": 4,
        "occasion": "Birthday",
        "date": future_date(),
        "start_time": "18:00",
        "hours": 2,
    }
    body.update(overrides)
    return body


# ---------------- health / menu / pages ----------------

def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json["database"] == "connected"


def test_menu(client):
    r = client.get("/api/menu")
    assert r.status_code == 200 and r.json[0]["name"] == "Latte"


def test_public_pages_render(client):
    for path in ("/", "/menu", "/login"):
        assert client.get(path).status_code == 200, path
    assert b"Latte" in client.get("/menu").data


def test_unknown_api_route_is_json_404(client):
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.json["status"] == "error"


def test_wrong_method_is_405(client):
    assert client.delete("/api/menu").status_code == 405


# ---------------- POST /api/reservations ----------------

def test_create_reservation_201(client, repo):
    r = client.post("/api/reservations", json=reservation())
    assert r.status_code == 201
    res = r.json["reservation"]
    assert res["reservation_token"].startswith("RSV-")
    assert res["state"] == "ACTIVE"
    assert res["estimated_price"] == 50 * 2 * 4
    assert r.headers["Location"].endswith(res["reservation_token"])
    assert len(repo.reservations) == 1


def test_server_ignores_client_supplied_price(client):
    r = client.post("/api/reservations", json=reservation(estimated_price=1))
    assert r.status_code == 201 and r.json["reservation"]["estimated_price"] == 400


def test_create_reservation_400_on_bad_fields(client, repo):
    r = client.post("/api/reservations", json=reservation(contact_number="123", name=""))
    assert r.status_code == 400
    assert set(r.json["errors"]) == {"contact_number", "name"}
    assert repo.reservations == []


def test_create_reservation_400_on_non_json(client):
    r = client.post("/api/reservations", data="name=x", content_type="application/x-www-form-urlencoded")
    assert r.status_code == 400


def test_create_reservation_400_on_malformed_json(client):
    r = client.post("/api/reservations", data="{bad json", content_type="application/json")
    assert r.status_code == 400


def test_create_reservation_409_when_event_booked(client):
    assert client.post("/api/reservations", json=reservation(reservation_type="event")).status_code == 201
    r = client.post("/api/reservations", json=reservation(start_time="19:00", hours=1))
    assert r.status_code == 409


def test_create_reservation_409_over_capacity(client):
    assert client.post("/api/reservations", json=reservation(number_of_guests=18)).status_code == 201
    assert client.post("/api/reservations", json=reservation(number_of_guests=3)).status_code == 409
    assert client.post("/api/reservations", json=reservation(number_of_guests=2)).status_code == 201


def test_back_to_back_bookings_do_not_conflict(client):
    assert client.post("/api/reservations", json=reservation(reservation_type="event", start_time="14:00", hours=2)).status_code == 201
    assert client.post("/api/reservations", json=reservation(reservation_type="event", start_time="16:00", hours=2)).status_code == 201


# ---------------- quote ----------------

def test_quote_200_does_not_save(client, repo):
    r = client.post("/api/reservations/quote",
                    json=reservation(reservation_type="event", hours=2.5, projector=True))
    assert r.status_code == 200
    assert r.json["estimated_price"] == (1000 + 150) * 3
    assert r.json["end_time"] == "21:00"
    assert repo.reservations == []


def test_quote_400_and_409(client):
    assert client.post("/api/reservations/quote", json=reservation(start_time="10:00")).status_code == 400
    client.post("/api/reservations", json=reservation(reservation_type="event"))
    assert client.post("/api/reservations/quote", json=reservation()).status_code == 409


# ---------------- GET reservations ----------------

def test_get_single_reservation_200_and_404(client):
    token = client.post("/api/reservations", json=reservation()).json["reservation"]["reservation_token"]
    r = client.get(f"/api/reservations/{token}")
    assert r.status_code == 200 and r.json["name"] == "Maria Santos"
    assert client.get("/api/reservations/RSV-NOPE").status_code == 404


def test_list_requires_login(client):
    assert client.get("/api/reservations").status_code == 401


def test_list_reservations_for_staff(client):
    client.post("/api/reservations", json=reservation())
    login(client, "staff", "staffpass1")
    r = client.get("/api/reservations?view=active")
    assert r.status_code == 200 and len(r.json) == 1
    assert client.get("/api/reservations?view=history").json == []
    assert client.get("/api/reservations?view=bogus").status_code == 400
    assert len(client.get("/api/reservations?q=maria").json) == 1


# ---------------- PATCH reservation state ----------------

def test_complete_and_cancel_flow(client):
    token = client.post("/api/reservations", json=reservation()).json["reservation"]["reservation_token"]
    url = f"/api/reservations/{token}"

    assert client.patch(url, json={"state": "COMPLETED"}).status_code == 401
    login(client, "staff", "staffpass1")
    assert client.patch(url, json={"state": "DONE"}).status_code == 400
    assert client.patch(url, json={"state": "COMPLETED"}).status_code == 200
    assert client.patch(url, json={"state": "CANCELLED"}).status_code == 409
    assert client.patch("/api/reservations/RSV-NOPE", json={"state": "CANCELLED"}).status_code == 404
    assert client.get("/api/reservations?view=history").json[0]["state"] == "COMPLETED"


def test_cancelled_slot_can_be_rebooked(client):
    token = client.post("/api/reservations", json=reservation(reservation_type="event")).json["reservation"]["reservation_token"]
    login(client, "staff", "staffpass1")
    client.patch(f"/api/reservations/{token}", json={"state": "CANCELLED"})
    assert client.post("/api/reservations", json=reservation()).status_code == 201


# ---------------- auth ----------------

def test_login_logout(client):
    assert login(client, "admin", "wrongpass").status_code == 401
    assert client.post("/api/auth/login", json={}).status_code == 400
    r = login(client, "admin", "adminpass1")
    assert r.status_code == 200 and r.json["redirect"] == "/admin"
    assert client.get("/api/auth/me").json["role"] == "admin"
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401


def test_dashboard_pages_are_protected_by_role(client):
    assert client.get("/admin").status_code == 302
    login(client, "staff", "staffpass1")
    assert client.get("/employee").status_code == 200
    r = client.get("/admin")
    assert r.status_code == 302 and r.headers["Location"].endswith("/employee")


def test_update_own_account(client, repo):
    login(client, "staff", "staffpass1")
    assert client.patch("/api/auth/me", json={"field": "username", "value": "admin"}).status_code == 409
    assert client.patch("/api/auth/me", json={"field": "username", "value": "x"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "password", "value": "short"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "password", "value": "staffpass1"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "role", "value": "admin"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "password", "value": "p&ss<word>1"}).status_code == 200
    assert client.patch("/api/auth/me", json={"field": "username", "value": "staff2"}).status_code == 200
    client.post("/api/auth/logout")
    assert login(client, "staff2", "p&ss<word>1").status_code == 200


# ---------------- employees (admin only) ----------------

def test_employee_management_requires_admin(client):
    assert client.get("/api/employees").status_code == 401
    login(client, "staff", "staffpass1")
    assert client.get("/api/employees").status_code == 403
    assert client.post("/api/employees", json={"username": "evil", "name": "Evil", "password": "evilpass1"}).status_code == 403


def test_employee_crud(client):
    login(client, "admin", "adminpass1")
    new = {"username": "barista", "name": "Bea Barista", "password": "coffee123"}
    assert client.post("/api/employees", json=new).status_code == 201
    assert client.post("/api/employees", json=new).status_code == 409
    assert client.post("/api/employees", json={**new, "username": "b2", "password": "x"}).status_code == 400
    assert {e["username"] for e in client.get("/api/employees").json} == {"staff", "barista"}

    assert client.put("/api/employees/barista/password", json={"password": "newpass123"}).status_code == 200
    assert client.put("/api/employees/ghost/password", json={"password": "newpass123"}).status_code == 404
    assert client.delete("/api/employees/barista").status_code == 405   # no deleting, only deactivating


def test_deactivate_and_reactivate_employee(client):
    staff = client.application.test_client()
    assert login(staff, "staff", "staffpass1").status_code == 200

    login(client, "admin", "adminpass1")
    assert client.patch("/api/employees/staff", json={"active": "no"}).status_code == 400
    assert client.patch("/api/employees/ghost", json={"active": False}).status_code == 404
    assert client.patch("/api/employees/admin", json={"active": False}).status_code == 404  # admins aren't employees
    r = client.patch("/api/employees/staff", json={"active": False})
    assert r.status_code == 200 and r.json["employee"]["active"] is False

    # already-logged-in employee is kicked out, and can't log back in
    assert staff.get("/api/reservations").status_code == 401
    assert login(staff, "staff", "staffpass1").status_code == 403
    assert login(staff, "staff", "wrongpass").status_code == 401   # wrong password still says 401

    # account still exists and can be reactivated
    listed = {e["username"]: e for e in client.get("/api/employees").json}
    assert listed["staff"]["active"] is False
    assert client.patch("/api/employees/staff", json={"active": True}).status_code == 200
    assert login(staff, "staff", "staffpass1").status_code == 200


# ---------------- menu management (admin only) ----------------

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def menu_form(**overrides):
    import io
    data = {"category": "Pastries", "name": "Ube Cheese Pandesal",
            "description": "Soft ube bread with cheese.", "price": "65"}
    data.update(overrides)
    if "image" not in data:
        data["image"] = (io.BytesIO(PNG), "ube.png")
    return data


def test_menu_management_requires_admin(client):
    assert client.post("/api/menu-items", data=menu_form()).status_code == 401
    login(client, "staff", "staffpass1")
    assert client.post("/api/menu-items", data=menu_form()).status_code == 403
    assert client.get("/api/menu-items").status_code == 403


def test_add_menu_item_with_photo(client):
    login(client, "admin", "adminpass1")
    r = client.post("/api/menu-items", data=menu_form())
    assert r.status_code == 201
    item = r.json["item"]
    assert item["has_upload"] is True and item["price"] == 65.0

    photo = client.get(f"/menu-images/{item['id']}")
    assert photo.status_code == 200 and photo.mimetype == "image/png" and photo.data == PNG
    assert b"Ube Cheese Pandesal" in client.get("/menu").data
    assert any(m["name"] == "Ube Cheese Pandesal" for m in client.get("/api/menu").json)


def test_add_menu_item_validation(client):
    import io
    login(client, "admin", "adminpass1")
    r = client.post("/api/menu-items", data=menu_form(name="", price="abc"))
    assert r.status_code == 400 and set(r.json["errors"]) == {"name", "price"}
    fake = (io.BytesIO(b"<script>alert(1)</script>"), "evil.png")
    r = client.post("/api/menu-items", data=menu_form(image=fake))
    assert r.status_code == 400 and "image" in r.json["errors"]
    big = (io.BytesIO(PNG + b"\x00" * (2 * 1024 * 1024)), "big.png")
    assert client.post("/api/menu-items", data=menu_form(image=big)).status_code in (400, 413)
    r = client.post("/api/menu-items", data={k: v for k, v in menu_form().items() if k != "image"})
    assert r.status_code == 400 and "image" in r.json["errors"]


def test_hide_and_show_menu_item(client):
    login(client, "admin", "adminpass1")
    assert client.patch("/api/menu-items/1", json={"available": "x"}).status_code == 400
    assert client.patch("/api/menu-items/999", json={"available": False}).status_code == 404
    assert client.patch("/api/menu-items/1", json={"available": False}).status_code == 200
    assert client.get("/api/menu").json == []                     # hidden from customers
    assert b"Latte" not in client.get("/menu").data
    assert len(client.get("/api/menu-items").json) == 1           # admin still sees it
    assert client.patch("/api/menu-items/1", json={"available": True}).status_code == 200
    assert b"Latte" in client.get("/menu").data


def test_missing_menu_image_is_404(client):
    assert client.get("/menu-images/12345").status_code == 404


def test_edit_menu_item_price(client):
    assert client.patch("/api/menu-items/1", json={"price": 150}).status_code == 401
    login(client, "staff", "staffpass1")
    assert client.patch("/api/menu-items/1", json={"price": 150}).status_code == 403
    client.post("/api/auth/logout")

    login(client, "admin", "adminpass1")
    for bad in (-1, 100001, "abc", True, None, "nan"):
        assert client.patch("/api/menu-items/1", json={"price": bad}).status_code == 400, bad
    assert client.patch("/api/menu-items/1", json={}).status_code == 400
    assert client.patch("/api/menu-items/999", json={"price": 150}).status_code == 404

    r = client.patch("/api/menu-items/1", json={"price": "155.555"})
    assert r.status_code == 200 and r.json["item"]["price"] == 155.56
    assert r.json["item"]["available"] is True             # other fields untouched
    assert b"PHP 155.56" in client.get("/menu").data       # customers see the new price
