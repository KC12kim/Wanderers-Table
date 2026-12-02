"""REST API: /api/...

Status codes used:
  200 OK, 201 Created,
  400 Bad Request (invalid input), 401 Unauthorized (not logged in),
  403 Forbidden (wrong role / deactivated account), 404 Not Found,
  409 Conflict (slot taken, username taken, reservation already closed),
  413 Payload Too Large (image upload), 503 (database down).
"""

import re
import secrets

from flask import Blueprint, jsonify, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import booking
from .auth import api_login_required, current_user, dashboard_for, public_user, repo

api = Blueprint("api", __name__, url_prefix="/api")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD = 8


def error(message, code, **extra):
    return jsonify(status="error", message=message, **extra), code


def json_body():
    """Parsed JSON object body, or None if missing/invalid."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def validate_username(username):
    if not isinstance(username, str) or not USERNAME_RE.match(username.strip()):
        return "Username must be 3-30 characters: letters, numbers, '.', '_' or '-'."
    return None


def validate_password(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters."
    if len(password) > 128:
        return "Password must be at most 128 characters."
    return None


# ------------------------------------------------------------------ health

@api.get("/health")
def health():
    try:
        repo().ping()
    except Exception:
        return jsonify(status="error", database="unreachable"), 503
    return jsonify(status="ok", database="connected"), 200


# -------------------------------------------------------------------- menu

@api.get("/menu")
def get_menu():
    """Public menu (hidden items are left out)."""
    return jsonify(repo().list_menu()), 200


# ------------------------------------------------------------ reservations

def _validated_reservation():
    """Return (data, None) or (None, error_response)."""
    body = json_body()
    if body is None:
        return None, error("Request body must be a JSON object.", 400)
    try:
        return booking.validate_reservation(body), None
    except booking.BookingError as exc:
        return None, error(str(exc), 400, errors=exc.errors)


@api.post("/reservations/quote")
def quote_reservation():
    """Check availability and price without saving anything."""
    data, err = _validated_reservation()
    if err:
        return err
    overlapping = repo().find_overlapping(data["date"], data["start_offset"], data["end_offset"])
    problem = booking.find_conflict(data, overlapping)
    if problem:
        return error(problem, 409)
    return jsonify(
        status="ok",
        estimated_price=data["estimated_price"],
        breakdown=data["breakdown"],
        start_time=data["start_time"],
        end_time=data["end_time"],
        hours=data["hours"],
    ), 200


@api.post("/reservations")
def create_reservation():
    """Validate, check availability, simulate GCash payment, and save."""
    data, err = _validated_reservation()
    if err:
        return err

    record = {k: v for k, v in data.items() if k not in ("breakdown", "requested_hours")}
    record["reservation_token"] = "RSV-" + secrets.token_hex(5).upper()
    record["payment_method"] = "GCASH"
    record["payment_id"] = "PAY-" + secrets.token_hex(6).upper()

    saved, problem = repo().create_reservation(
        record, lambda overlapping: booking.find_conflict(data, overlapping))
    if problem:
        return error(problem, 409)

    saved["breakdown"] = data["breakdown"]
    response = jsonify(status="created", reservation=saved)
    response.status_code = 201
    response.headers["Location"] = url_for("api.get_reservation", token=saved["reservation_token"])
    return response


@api.get("/reservations")
@api_login_required("admin", "employee")
def list_reservations():
    view = request.args.get("view")
    if view not in (None, "active", "history"):
        return error("view must be 'active' or 'history'.", 400)
    search = (request.args.get("q") or "").strip()[:100] or None
    return jsonify(repo().list_reservations(view, search)), 200


@api.get("/reservations/<token>")
def get_reservation(token):
    """Look up one booking by its reservation ID (shown to the customer)."""
    reservation = repo().get_reservation(token)
    if reservation is None:
        return error("Reservation not found.", 404)
    return jsonify(reservation), 200


@api.patch("/reservations/<token>")
@api_login_required("admin", "employee")
def update_reservation(token):
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    new_state = body.get("state")
    if new_state not in ("COMPLETED", "CANCELLED"):
        return error("state must be 'COMPLETED' or 'CANCELLED'.", 400)
    reservation, problem = repo().set_reservation_state(token, new_state)
    if problem == "not_found":
        return error("Reservation not found.", 404)
    if problem == "not_active":
        return error("Only ACTIVE reservations can be completed or cancelled.", 409)
    return jsonify(status="updated", reservation=reservation), 200


# -------------------------------------------------------------------- auth

@api.post("/auth/login")
def login():
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    username = body.get("username")
    password = body.get("password")
    if not isinstance(username, str) or not isinstance(password, str) or not username.strip() or not password:
        return error("Username and password are required.", 400)

    user = repo().get_user_by_username(username.strip())
    if user is None or not check_password_hash(user["password_hash"], password):
        return error("Invalid username or password.", 401)
    if not user.get("active", True):
        return error("This account has been deactivated. Please contact the admin.", 403)

    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    return jsonify(status="ok", user=public_user(user), redirect=dashboard_for(user)), 200


@api.post("/auth/logout")
def logout():
    session.clear()
    return jsonify(status="ok"), 200


@api.get("/auth/me")
@api_login_required()
def me():
    return jsonify(public_user(current_user())), 200


@api.patch("/auth/me")
@api_login_required()
def update_me():
    """Change your own username, name, or password: {"field": ..., "value": ...}"""
    user = current_user()
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    field, value = body.get("field"), body.get("value")

    if field == "username":
        problem = validate_username(value)
        if problem:
            return error(problem, 400)
        value = value.strip()
        if repo().username_taken(value, exclude_id=user["id"]):
            return error("Username already taken.", 409)
        repo().update_user_field(user["id"], "username", value)
    elif field == "name":
        if not isinstance(value, str) or not 2 <= len(value.strip()) <= 100:
            return error("Name must be 2 to 100 characters.", 400)
        repo().update_user_field(user["id"], "name", value.strip())
    elif field == "password":
        problem = validate_password(value)
        if problem:
            return error(problem, 400)
        if check_password_hash(user["password_hash"], value):
            return error("New password cannot be the same as the current password.", 400)
        repo().update_user_field(user["id"], "password_hash", generate_password_hash(value))
    else:
        return error("field must be 'username', 'name', or 'password'.", 400)

    return jsonify(status="updated", user=public_user(repo().get_user(user["id"]))), 200


# --------------------------------------------------------- employees (admin)

@api.get("/employees")
@api_login_required("admin")
def list_employees():
    return jsonify(repo().list_employees()), 200


@api.post("/employees")
@api_login_required("admin")
def create_employee():
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    username, name, password = body.get("username"), body.get("name"), body.get("password")
    problem = (validate_username(username)
               or (None if isinstance(name, str) and 2 <= len(name.strip()) <= 100
                   else "Name must be 2 to 100 characters.")
               or validate_password(password))
    if problem:
        return error(problem, 400)
    username = username.strip()
    if repo().username_taken(username):
        return error("Username already taken.", 409)
    employee = repo().create_user(username, name.strip(), generate_password_hash(password), "employee")
    return jsonify(status="created", employee=employee), 201


@api.patch("/employees/<username>")
@api_login_required("admin")
def set_employee_status(username):
    """Deactivate or reactivate an employee: {"active": false} / {"active": true}.
    Accounts are never deleted, so their history stays intact."""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    active = body.get("active")
    if not isinstance(active, bool):
        return error("active must be true or false.", 400)
    employee = repo().set_employee_active(username, active)
    if employee is None:
        return error("Employee not found.", 404)
    return jsonify(status="updated", employee=employee), 200


@api.put("/employees/<username>/password")
@api_login_required("admin")
def reset_employee_password(username):
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    password = body.get("password")
    problem = validate_password(password)
    if problem:
        return error(problem, 400)
    if not repo().set_employee_password(username, generate_password_hash(password)):
        return error("Employee not found.", 404)
    return jsonify(status="updated"), 200


# ------------------------------------------------------- menu items (admin)

MAX_IMAGE_BYTES = 2 * 1024 * 1024
IMAGE_SIGNATURES = (
    (bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]), "image/png"),
    (bytes([0xFF, 0xD8, 0xFF]), "image/jpeg"),
)


def detect_image_type(data):
    """Check the file's actual bytes (not just its name) to find its type."""
    for signature, mime in IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def parse_price(value):
    try:
        price = round(float(value), 2)
    except (TypeError, ValueError):
        return None
    return price if 0 <= price <= 100000 else None


@api.get("/menu-items")
@api_login_required("admin")
def list_menu_items():
    """All menu items, including hidden ones (admin view)."""
    return jsonify(repo().list_menu(include_hidden=True)), 200


@api.post("/menu-items")
@api_login_required("admin")
def create_menu_item():
    """Add a menu item. Send as multipart/form-data:
    category, name, description, price, image (PNG/JPEG/WebP, max 2 MB)."""
    form = request.form
    category = (form.get("category") or "").strip()
    name = (form.get("name") or "").strip()
    description = (form.get("description") or "").strip()
    price = parse_price(form.get("price"))
    upload = request.files.get("image")

    errors = {}
    if not 2 <= len(category) <= 40:
        errors["category"] = "Category must be 2 to 40 characters."
    if not 2 <= len(name) <= 80:
        errors["name"] = "Name must be 2 to 80 characters."
    if len(description) > 200:
        errors["description"] = "Description must be at most 200 characters."
    if price is None:
        errors["price"] = "Price must be a number from 0 to 100,000."

    image_data = image_type = None
    if upload is None or not upload.filename:
        errors["image"] = "Please choose a photo."
    else:
        image_data = upload.read(MAX_IMAGE_BYTES + 1)
        if len(image_data) > MAX_IMAGE_BYTES:
            errors["image"] = "Photo must be 2 MB or smaller."
        else:
            image_type = detect_image_type(image_data)
            if image_type is None:
                errors["image"] = "Photo must be a PNG, JPEG or WebP image."

    if errors:
        return error("; ".join(errors.values()), 400, errors=errors)

    item = repo().create_menu_item(category, name, description, price, image_data, image_type)
    return jsonify(status="created", item=item), 201


@api.patch("/menu-items/<int:item_id>")
@api_login_required("admin")
def update_menu_item(item_id):
    """Edit an item's price and/or show or hide it on the public menu.
    Body: {"price": 150} and/or {"available": true|false}."""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    if "price" not in body and "available" not in body:
        return error("Send 'price' and/or 'available'.", 400)

    changes = {}
    if "price" in body:
        price = parse_price(body["price"]) if not isinstance(body["price"], bool) else None
        if price is None:
            return error("Price must be a number from 0 to 100,000.", 400)
        changes["price"] = price
    if "available" in body:
        if not isinstance(body["available"], bool):
            return error("available must be true or false.", 400)
        changes["available"] = body["available"]

    item = repo().update_menu_item(item_id, changes)
    if item is None:
        return error("Menu item not found.", 404)
    return jsonify(status="updated", item=item), 200
