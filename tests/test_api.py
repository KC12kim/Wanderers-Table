"""API tests: every route and status code the rubric asks for."""

from datetime import timedelta

from werkzeug.security import generate_password_hash

from conftest import login

from cafe.booking import now_manila


def future_date(days=10):   # far enough ahead for events (1 week minimum)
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
        "tables": 1,
        "extra_chairs": 0,
        "payment_reference": "1234567890123",
    }
    body.update(overrides)
    return body


def event(**overrides):
    return reservation(**{"reservation_type": "event", "tables": 5, "number_of_guests": 20, **overrides})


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
    assert res["estimated_price"] == 200 + 100 * 2          # 1 table for 2 hours
    assert res["tables"] == 1 and res["extra_chairs"] == 0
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
    assert client.post("/api/reservations", json=event()).status_code == 201
    r = client.post("/api/reservations", json=reservation(start_time="19:00", hours=1))
    assert r.status_code == 409


def test_create_reservation_409_over_capacity(client):
    for _ in range(4):                                       # 8 of the 10 tables
        assert client.post("/api/reservations", json=reservation(tables=2, number_of_guests=8)).status_code == 201
    assert client.post("/api/reservations", json=reservation(tables=1)).status_code == 201   # 9 tables
    r = client.post("/api/reservations", json=reservation(tables=2, number_of_guests=8))
    assert r.status_code == 409 and "1 table(s) left" in r.json["message"]
    assert client.post("/api/reservations", json=reservation(tables=1)).status_code == 201   # the last one


def test_overtime_allowance_is_kept_free(client):
    # regular 18:00-20:00 may run over until 20:30
    assert client.post("/api/reservations", json=reservation(start_time="18:00", hours=2)).status_code == 201
    assert client.post("/api/reservations", json=event(start_time="20:00", hours=2)).status_code == 409
    assert client.post("/api/reservations", json=event(start_time="21:00", hours=2)).status_code == 201


def test_events_one_after_another_leave_an_hour_for_overtime(client):
    assert client.post("/api/reservations", json=event(start_time="12:00", hours=2)).status_code == 201
    assert client.post("/api/reservations", json=event(start_time="14:00", hours=2)).status_code == 409
    assert client.post("/api/reservations", json=event(start_time="15:00", hours=2)).status_code == 201


def test_event_needs_a_week_ahead_over_the_api(client):
    r = client.post("/api/reservations", json=event(date=future_date(3)))
    assert r.status_code == 400 and "date" in r.json["errors"]


# ---------------- quote ----------------

def test_quote_200_does_not_save(client, repo):
    r = client.post("/api/reservations/quote",
                    json=event(tables=10, extra_chairs=10, number_of_guests=50, hours=3))
    assert r.status_code == 200
    assert r.json["estimated_price"] == 10 * 200 + 10 * 3 * 100 + 10 * 50
    assert r.json["end_time"] == "21:00"
    assert r.json["overtime_minutes"] == 60 and r.json["overtime_fee"] == 1000
    assert repo.reservations == []


def test_quote_400_and_409(client):
    assert client.post("/api/reservations/quote", json=reservation(start_time="09:00")).status_code == 400
    client.post("/api/reservations", json=event())
    assert client.post("/api/reservations/quote", json=reservation()).status_code == 409


# ---------------- GET reservations ----------------

def test_get_single_reservation_200_and_404(client):
    token = client.post("/api/reservations", json=reservation()).json["reservation"]["reservation_token"]
    r = client.get(f"/api/reservations/{token}")
    assert r.status_code == 200 and r.json["name"] == "Maria Santos"
    assert client.get("/api/reservations/RSV-NOPE").status_code == 404


def test_list_requires_login(client):
    assert client.get("/api/reservations").status_code == 401


def test_list_reservations_for_admin(client):
    client.post("/api/reservations", json=reservation())
    login(client, "admin", "adminpass1")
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
    login(client, "admin", "adminpass1")
    assert client.patch(url, json={"state": "DONE"}).status_code == 400
    assert client.patch(url, json={"state": "COMPLETED"}).status_code == 200
    assert client.patch(url, json={"state": "CANCELLED"}).status_code == 409
    assert client.patch("/api/reservations/RSV-NOPE", json={"state": "CANCELLED"}).status_code == 404
    assert client.get("/api/reservations?view=history").json[0]["state"] == "COMPLETED"


def test_cancelled_slot_can_be_rebooked(client):
    token = client.post("/api/reservations", json=event()).json["reservation"]["reservation_token"]
    login(client, "admin", "adminpass1")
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


def test_admin_dashboard_requires_login(client):
    assert client.get("/admin").status_code == 302
    login(client, "admin", "adminpass1")
    assert client.get("/admin").status_code == 200
    assert client.get("/employee").status_code == 404        # employee accounts are gone
    assert client.get("/api/employees").status_code == 404


def test_leftover_non_admin_account_cannot_log_in(client, repo):
    repo.create_user("oldstaff", "Old Staff", generate_password_hash("oldpass123"), "employee")
    assert login(client, "oldstaff", "oldpass123").status_code == 403
    assert client.get("/api/auth/me").status_code == 401


def test_update_own_account(client, repo):
    repo.create_user("other", "Other Admin", generate_password_hash("otherpass1"), "admin")
    login(client, "admin", "adminpass1")
    assert client.patch("/api/auth/me", json={"field": "username", "value": "other"}).status_code == 409
    assert client.patch("/api/auth/me", json={"field": "username", "value": "x"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "password", "value": "short"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "password", "value": "adminpass1"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "role", "value": "admin"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "password", "value": "p&ss<word>1"}).status_code == 200
    assert client.patch("/api/auth/me", json={"field": "username", "value": "admin2"}).status_code == 200
    client.post("/api/auth/logout")
    assert login(client, "admin2", "p&ss<word>1").status_code == 200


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
    assert client.get("/api/menu-items").status_code == 401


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

def test_update_own_email(client, repo):
    repo.create_user("other", "Other Admin", generate_password_hash("otherpass1"), "admin", "other@example.com")
    login(client, "admin", "adminpass1")
    assert client.patch("/api/auth/me", json={"field": "email", "value": "x"}).status_code == 400
    assert client.patch("/api/auth/me", json={"field": "email", "value": "Other@example.com"}).status_code == 409
    r = client.patch("/api/auth/me", json={"field": "email", "value": "boss@example.com"})
    assert r.status_code == 200 and r.json["user"]["email"] == "boss@example.com"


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

    r = client.post("/api/auth/forgot-password", json={"email": "Admin@Example.com"})
    assert r.status_code == 200 and r.json["message"] == unknown.json["message"]
    assert len(mailer.sent) == 1 and mailer.sent[0][0] == "admin@example.com"
    token = _reset_token(mailer)

    # asking again right away doesn't send another email
    client.post("/api/auth/forgot-password", json={"email": "admin@example.com"})
    assert len(mailer.sent) == 1

    page = client.get(f"/reset-password?token={token}")
    assert page.status_code == 200 and b"admin" in page.data and b'id="resetForm"' in page.data
    assert page.headers["Referrer-Policy"] == "no-referrer"
    assert b"invalid or has expired" in client.get("/reset-password?token=wrong").data

    assert client.post("/api/auth/reset-password", json={"token": token, "password": "short"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": "wrong", "password": "brandnew123"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "brandnew123"}).status_code == 200

    # the link works only once
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "another123"}).status_code == 400
    assert b"invalid or has expired" in client.get(f"/reset-password?token={token}").data

    assert login(client, "admin", "adminpass1").status_code == 401
    assert login(client, "admin", "brandnew123").status_code == 200


def test_reset_link_expires(client, repo, mailer):
    from datetime import datetime, timedelta, timezone
    client.post("/api/auth/forgot-password", json={"email": "admin@example.com"})
    token = _reset_token(mailer)
    repo.resets[-1]["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "brandnew123"}).status_code == 400


def test_deactivated_account_gets_no_reset_link(client, repo, mailer):
    repo.users[1]["active"] = False
    client.post("/api/auth/forgot-password", json={"email": "admin@example.com"})
    assert mailer.sent == []



def test_rename_menu_category(client):
    assert client.patch("/api/menu-categories/1", json={"name": "Hot Coffee"}).status_code == 401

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

    guest = client.application.test_client()
    assert guest.put("/api/menu-categories/order", json={"ids": [1, 2, 3]}).status_code == 401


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


# ---------------- admin confirms the GCash payment ----------------

def test_admin_records_payment_and_balance_updates(client):
    token = client.post("/api/reservations", json=reservation()).json["reservation"]["reservation_token"]
    url = f"/api/reservations/{token}/payment"
    assert client.post(url, json={"amount_received": 200}).status_code == 401

    login(client, "admin", "adminpass1")
    before = client.get(f"/api/reservations/{token}").json
    assert before["payment_verified"] is False and before["balance"] == 200

    for bad in (None, 0, -5, 401, "abc", True):
        r = client.post(url, json={"amount_received": bad})
        assert r.status_code == 400 and "amount_received" in r.json["errors"], bad
    assert client.post("/api/reservations/RSV-NOPE/payment", json={"amount_received": 10}).status_code == 404

    r = client.post(url, json={"amount_received": 150})          # customer paid less than asked
    res = r.json["reservation"]
    assert r.status_code == 200 and res["payment_verified"] is True
    assert res["amount_paid"] == 150 and res["balance"] == 250 and res["payment_verified_by"] == "admin"

    r = client.post(url, json={"amount_received": "200"})        # correcting the amount
    assert r.json["reservation"]["balance"] == 200

    client.patch(f"/api/reservations/{token}", json={"state": "CANCELLED"})
    assert client.post(url, json={"amount_received": 200}).status_code == 409


def test_customer_lookup_hides_contact_details(client):
    token = client.post("/api/reservations", json=reservation()).json["reservation"]["reservation_token"]
    public = client.get(f"/api/reservations/{token.lower()}").json      # ID is not case-sensitive
    assert public["state"] == "ACTIVE" and public["payment_verified"] is False
    assert public["balance"] == 200 and "email" not in public and "contact_number" not in public

    login(client, "admin", "adminpass1")
    full = client.get(f"/api/reservations/{token}").json
    assert full["email"] == "maria@example.com" and full["contact_number"] == "09181234567"
