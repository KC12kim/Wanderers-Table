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
        "payment_reference": "1234567890123",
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


def test_create_reservation_saves_gcash_reference(client):
    r = client.post("/api/reservations", json=reservation(payment_reference="1234 567 890123"))
    assert r.status_code == 201
    assert r.json["reservation"]["payment_id"] == "1234567890123"


def test_create_reservation_400_without_valid_reference(client, repo):
    for bad in (None, "", "12345", "12345678901234", "abcdefghijklm"):
        r = client.post("/api/reservations", json=reservation(payment_reference=bad))
        assert r.status_code == 400 and "payment_reference" in r.json["errors"]
    assert repo.reservations == []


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
    new = {"username": "barista", "name": "Bea Barista", "email": "bea@example.com", "password": "coffee123"}
    assert client.post("/api/employees", json={**new, "email": "nope"}).status_code == 400
    assert client.post("/api/employees", json={**new, "email": "STAFF@example.com"}).status_code == 409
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


def test_edit_menu_item_name(client):
    login(client, "admin", "adminpass1")
    for bad in ("", "x", "y" * 81, 123, None):
        assert client.patch("/api/menu-items/1", json={"name": bad}).status_code == 400, bad
    r = client.patch("/api/menu-items/1", json={"name": "  Spanish Latte  "})
    assert r.status_code == 200 and r.json["item"]["name"] == "Spanish Latte"
    assert r.json["item"]["price"] == 140.0                  # other fields untouched
    assert b"Spanish Latte" in client.get("/menu").data


def test_replace_menu_item_photo(client):
    import io
    url = "/api/menu-items/1/photo"
    photo = lambda data=PNG, name="new.png": {"image": (io.BytesIO(data), name)}

    assert client.put(url, data=photo()).status_code == 401
    login(client, "staff", "staffpass1")
    assert client.put(url, data=photo()).status_code == 403
    client.post("/api/auth/logout")

    login(client, "admin", "adminpass1")
    assert client.put(url, data={}).status_code == 400
    assert client.put(url, data=photo(b"not an image", "x.png")).status_code == 400
    assert client.put("/api/menu-items/999/photo", data=photo()).status_code == 404

    # Seed item used a static file; after replacing, it's served from the database
    jpeg = b"\xff\xd8\xff" + b"\x01" * 32
    r = client.put(url, data=photo(jpeg, "new.jpg"))
    assert r.status_code == 200 and r.json["item"]["has_upload"] is True
    served = client.get("/menu-images/1")
    assert served.status_code == 200 and served.mimetype == "image/jpeg" and served.data == jpeg
    assert b"/menu-images/1" in client.get("/menu").data

    # Unchanged photo -> 304; replaced photo -> new ETag, so browsers see the new one
    etag = served.headers["ETag"]
    assert client.get("/menu-images/1", headers={"If-None-Match": etag}).status_code == 304
    client.put(url, data=photo())
    assert client.get("/menu-images/1", headers={"If-None-Match": etag}).status_code == 200


def test_edit_menu_item_category_and_description(client):
    assert client.patch("/api/menu-items/1", json={"category": "Drinks"}).status_code == 401
    login(client, "admin", "adminpass1")

    for bad in ("", "x", "c" * 41, 5, None):
        assert client.patch("/api/menu-items/1", json={"category": bad}).status_code == 400, bad
    for bad in ("d" * 201, 5, None):
        assert client.patch("/api/menu-items/1", json={"description": bad}).status_code == 400, bad

    # Moving to a category that doesn't exist is refused
    r = client.patch("/api/menu-items/1", json={"category": "Drinks"})
    assert r.status_code == 400 and "doesn't exist" in r.json["message"]
    assert client.post("/api/menu-categories", json={"name": "Drinks"}).status_code == 201

    r = client.patch("/api/menu-items/1", json={"category": " drinks ", "description": " Creamy and sweet. "})
    assert r.status_code == 200
    item = r.json["item"]
    assert item["category"] == "Drinks" and item["description"] == "Creamy and sweet."
    assert item["name"] == "Latte" and item["price"] == 140.0     # other fields untouched

    page = client.get("/menu").data
    assert b"Drinks" in page and b"Creamy and sweet." in page

    # Description may be cleared
    r = client.patch("/api/menu-items/1", json={"description": ""})
    assert r.status_code == 200 and r.json["item"]["description"] == ""



def test_menu_categories(client):
    assert client.get("/api/menu-categories").status_code == 401
    assert client.post("/api/menu-categories", json={"name": "Rice Meals"}).status_code == 401
    login(client, "staff", "staffpass1")
    assert client.post("/api/menu-categories", json={"name": "Rice Meals"}).status_code == 403
    client.post("/api/auth/logout")

    login(client, "admin", "adminpass1")
    cats = client.get("/api/menu-categories").json
    assert [c["name"] for c in cats] == ["Coffee", "Pastries"]
    assert cats[0]["item_count"] == 1 and cats[1]["item_count"] == 0

    for bad in ("", "x", "c" * 41, 7, None):
        assert client.post("/api/menu-categories", json={"name": bad}).status_code == 400, bad
    assert client.post("/api/menu-categories", data="nope").status_code == 400

    r = client.post("/api/menu-categories", json={"name": "  Rice   Meals "})
    assert r.status_code == 201 and r.json["category"]["name"] == "Rice Meals"
    assert client.post("/api/menu-categories", json={"name": "rice meals"}).status_code == 409   # same name, any case
    assert client.post("/api/menu-categories", json={"name": "COFFEE"}).status_code == 409

    # New category goes last; empty categories don't appear on the customer menu
    assert [c["name"] for c in client.get("/api/menu-categories").json][-1] == "Rice Meals"
    assert b"Rice Meals" not in client.get("/menu").data

    # Adding an item to it makes it appear
    r = client.post("/api/menu-items", data=menu_form(category="rice meals", name="Tapsilog"))
    assert r.status_code == 201 and r.json["item"]["category"] == "Rice Meals"
    page = client.get("/menu").data.decode()
    assert "Rice Meals" in page and page.index("Coffee") < page.index("Rice Meals")


def test_add_item_needs_existing_category(client):
    login(client, "admin", "adminpass1")
    r = client.post("/api/menu-items", data=menu_form(category="Desserts"))
    assert r.status_code == 400 and "category" in r.json["errors"]


# ---------------- email + forgot password ----------------

def test_change_employee_email(client):
    login(client, "admin", "adminpass1")
    assert client.put("/api/employees/staff/email", json={"email": "bad"}).status_code == 400
    assert client.put("/api/employees/ghost/email", json={"email": "g@example.com"}).status_code == 404
    assert client.put("/api/employees/admin/email", json={"email": "a@example.com"}).status_code == 404
    client.patch("/api/auth/me", json={"field": "email", "value": "boss@example.com"})
    assert client.put("/api/employees/staff/email", json={"email": "Boss@example.com"}).status_code == 409
    r = client.put("/api/employees/staff/email", json={"email": "new.staff@example.com"})
    assert r.status_code == 200 and r.json["employee"]["email"] == "new.staff@example.com"
    listed = {e["username"]: e for e in client.get("/api/employees").json}
    assert listed["staff"]["email"] == "new.staff@example.com"


def test_update_own_email(client):
    login(client, "admin", "adminpass1")
    assert client.patch("/api/auth/me", json={"field": "email", "value": "x"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "email", "value": "staff@example.com"}).status_code == 409
    r = client.patch("/api/auth/me", json={"field": "email", "value": "admin@example.com"})
    assert r.status_code == 200 and r.json["user"]["email"] == "admin@example.com"


def _reset_token(mailer):
    import re
    text = mailer.sent[-1][2]
    return re.search(r"/reset-password\?token=([\w-]+)", text).group(1)


def test_forgot_password_full_flow(client, mailer):
    assert client.post("/api/auth/forgot-password", json={"email": "not-an-email"}).status_code == 400
    assert client.post("/api/auth/forgot-password", data="x").status_code == 400

    # unknown email: same answer, nothing sent
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert unknown.status_code == 200 and mailer.sent == []

    r = client.post("/api/auth/forgot-password", json={"email": "Staff@Example.com"})
    assert r.status_code == 200 and r.json["message"] == unknown.json["message"]
    assert len(mailer.sent) == 1 and mailer.sent[0][0] == "staff@example.com"
    token = _reset_token(mailer)

    # asking again right away doesn't send another email
    client.post("/api/auth/forgot-password", json={"email": "staff@example.com"})
    assert len(mailer.sent) == 1

    page = client.get(f"/reset-password?token={token}")
    assert page.status_code == 200 and b"staff" in page.data and b'id="resetForm"' in page.data
    assert page.headers["Referrer-Policy"] == "no-referrer"
    assert b"invalid or has expired" in client.get("/reset-password?token=wrong").data

    assert client.post("/api/auth/reset-password", json={"token": token, "password": "short"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": "wrong", "password": "brandnew123"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "brandnew123"}).status_code == 200

    # the link works only once
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "another123"}).status_code == 400
    assert b"invalid or has expired" in client.get(f"/reset-password?token={token}").data

    assert login(client, "staff", "staffpass1").status_code == 401
    assert login(client, "staff", "brandnew123").status_code == 200


def test_reset_link_expires(client, repo, mailer):
    from datetime import datetime, timedelta, timezone
    client.post("/api/auth/forgot-password", json={"email": "staff@example.com"})
    token = _reset_token(mailer)
    repo.resets[-1]["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "brandnew123"}).status_code == 400


def test_deactivated_employee_gets_no_reset_link(client, mailer):
    login(client, "admin", "adminpass1")
    client.patch("/api/employees/staff", json={"active": False})
    client.post("/api/auth/forgot-password", json={"email": "staff@example.com"})
    assert mailer.sent == []



def test_rename_menu_category(client):
    assert client.patch("/api/menu-categories/1", json={"name": "Hot Coffee"}).status_code == 401
    login(client, "staff", "staffpass1")
    assert client.patch("/api/menu-categories/1", json={"name": "Hot Coffee"}).status_code == 403
    client.post("/api/auth/logout")

    login(client, "admin", "adminpass1")
    for bad in ("", "x", "c" * 41, 5, None):
        assert client.patch("/api/menu-categories/1", json={"name": bad}).status_code == 400, bad
    assert client.patch("/api/menu-categories/99", json={"name": "Teas"}).status_code == 404
    assert client.patch("/api/menu-categories/1", json={"name": "pastries"}).status_code == 409

    r = client.patch("/api/menu-categories/1", json={"name": " Hot   Coffee "})
    assert r.status_code == 200 and r.json["category"]["name"] == "Hot Coffee"
    # Items move with the category, and the menu shows the new name
    assert client.get("/api/menu-items").json[0]["category"] == "Hot Coffee"
    page = client.get("/menu").data
    assert b"Hot Coffee" in page and b">Coffee<" not in page
    # Changing only the capitals of its own name is allowed
    assert client.patch("/api/menu-categories/1", json={"name": "HOT COFFEE"}).status_code == 200


def test_reorder_menu_categories(client):
    login(client, "admin", "adminpass1")
    client.post("/api/menu-categories", json={"name": "Snacks"})          # id 3
    client.post("/api/menu-items", data=menu_form(category="Snacks", name="Nachos"))
    client.post("/api/menu-items", data=menu_form(category="Pastries", name="Ensaymada"))

    for bad in (None, [], "1,2,3", [1, 2], [1, 2, 2], [1, 2, 3, 4], [1, 2, True], [1.0, 2, 3]):
        assert client.put("/api/menu-categories/order", json={"ids": bad}).status_code == 400, bad

    r = client.put("/api/menu-categories/order", json={"ids": [3, 1, 2]})
    assert r.status_code == 200
    assert [c["name"] for c in r.json["categories"]] == ["Snacks", "Coffee", "Pastries"]

    page = client.get("/menu").data.decode()
    assert page.index("Snacks") < page.index("Coffee") < page.index("Pastries")

    staff = client.application.test_client()
    login(staff, "staff", "staffpass1")
    assert staff.put("/api/menu-categories/order", json={"ids": [1, 2, 3]}).status_code == 403


# ---------------- 50% downpayment ----------------

def test_split_payment_halves_total():
    from cafe.booking import split_payment
    assert split_payment(400) == (200.0, 200.0)
    assert split_payment(75) == (37.5, 37.5)
    assert split_payment(0.05) == (0.03, 0.02)   # odd centavo goes to the downpayment


def test_quote_and_booking_include_downpayment(client):
    q = client.post("/api/reservations/quote", json=reservation()).json
    assert (q["estimated_price"], q["downpayment"], q["balance"]) == (400, 200, 200)
    res = client.post("/api/reservations", json=reservation()).json["reservation"]
    assert (res["downpayment"], res["balance"]) == (200, 200)
    assert client.get(f"/api/reservations/{res['reservation_token']}").json["downpayment"] == 200
