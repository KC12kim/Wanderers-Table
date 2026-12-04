"""REST API: /api/...

Status codes used:
  200 OK, 201 Created,
  400 Bad Request (invalid input), 401 Unauthorized (not logged in),
  403 Forbidden (wrong role / deactivated account), 404 Not Found,
  409 Conflict (slot taken, username taken, reservation already closed),
  413 Payload Too Large (image upload), 503 (database down).
"""

import hashlib
import re
import secrets

from flask import Blueprint, current_app, jsonify, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import booking
from .auth import api_login_required, current_user, dashboard_for, public_user, repo

api = Blueprint("api", __name__, url_prefix="/api")

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD = 8
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RESET_LINK_MINUTES = 30
RESET_COOLDOWN_SECONDS = 60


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


def validate_email(email):
    if not isinstance(email, str) or len(email.strip()) > 254 or not EMAIL_RE.match(email.strip()):
        return "Enter a valid email address."
    return None


def hash_reset_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ health

@api.get("/health")
def health():
    try:
        repo().ping()
    except Exception as exc:
        current_app.logger.error("Health check: database unreachable: %r", exc)
        return jsonify(status="error", database="unreachable"), 503
    return jsonify(status="ok", database="connected"), 200


# -------------------------------------------------------------------- menu

@api.get("/menu")
def get_menu():
    """Public menu (hidden items are left out)."""
    return jsonify(repo().list_menu()), 200


# ------------------------------------------------------------ reservations

def with_payment_split(reservation):
    """Add the downpayment (paid by GCash) and the balance due on arrival."""
    if reservation is not None:
        reservation["downpayment"], reservation["balance"] = booking.split_payment(reservation["estimated_price"])
    return reservation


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
    downpayment, balance = booking.split_payment(data["estimated_price"])
    return jsonify(
        status="ok",
        estimated_price=data["estimated_price"],
        downpayment=downpayment,
        balance=balance,
        breakdown=data["breakdown"],
        start_time=data["start_time"],
        end_time=data["end_time"],
        hours=data["hours"],
    ), 200


GCASH_REF_RE = re.compile(r"^\d{13}$")


@api.post("/reservations")
def create_reservation():
    """Validate, check availability, and save.

    The customer pays a 50% downpayment by scanning the GCash QR code and sends the
    13-digit reference number from their GCash receipt as
    "payment_reference". Staff check it against the cafe's GCash app."""
    data, err = _validated_reservation()
    if err:
        return err
    body = json_body() or {}
    reference = "".join(str(body.get("payment_reference") or "").split())  # allow spaces
    if not GCASH_REF_RE.match(reference):
        message = "Enter the 13-digit reference number from your GCash receipt."
        return error(message, 400, errors={"payment_reference": message})

    record = {k: v for k, v in data.items() if k not in ("breakdown", "requested_hours")}
    record["reservation_token"] = "RSV-" + secrets.token_hex(5).upper()
    record["payment_method"] = "GCASH"
    record["payment_id"] = reference

    saved, problem = repo().create_reservation(
        record, lambda overlapping: booking.find_conflict(data, overlapping))
    if problem:
        return error(problem, 409)

    saved["breakdown"] = data["breakdown"]
    response = jsonify(status="created", reservation=with_payment_split(saved))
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
    return jsonify([with_payment_split(r) for r in repo().list_reservations(view, search)]), 200


@api.get("/reservations/<token>")
def get_reservation(token):
    """Look up one booking by its reservation ID (shown to the customer)."""
    reservation = repo().get_reservation(token)
    if reservation is None:
        return error("Reservation not found.", 404)
    return jsonify(with_payment_split(reservation)), 200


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
    return jsonify(status="updated", reservation=with_payment_split(reservation)), 200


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
    elif field == "email":
        problem = validate_email(value)
        if problem:
            return error(problem, 400)
        value = value.strip()
        if repo().email_taken(value, exclude_id=user["id"]):
            return error("That email is already used by another account.", 409)
        repo().update_user_field(user["id"], "email", value)
    elif field == "password":
        problem = validate_password(value)
        if problem:
            return error(problem, 400)
        if check_password_hash(user["password_hash"], value):
            return error("New password cannot be the same as the current password.", 400)
        repo().update_user_field(user["id"], "password_hash", generate_password_hash(value))
    else:
        return error("field must be 'username', 'name', 'email', or 'password'.", 400)

    return jsonify(status="updated", user=public_user(repo().get_user(user["id"]))), 200


@api.post("/auth/forgot-password")
def forgot_password():
    """Email a one-time password reset link: {"email": ...}

    Always answers the same way, so it can't be used to find out which
    email addresses have accounts."""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    email = body.get("email")
    problem = validate_email(email)
    if problem:
        return error(problem, 400)

    user = repo().get_user_by_email(email.strip())
    if user is not None and user.get("active", True):
        token = secrets.token_urlsafe(32)
        if repo().create_password_reset(user["id"], hash_reset_token(token),
                                        RESET_LINK_MINUTES, RESET_COOLDOWN_SECONDS):
            link = url_for("pages.reset_password", token=token, _external=True)
            current_app.extensions["mailer"].send(
                user["email"],
                "Reset your password - The Wanderer's Table",
                f"Hi {user['name']},\n\n"
                f"Someone asked to reset the password for your staff account ({user['username']}).\n"
                f"Open this link to choose a new password:\n\n{link}\n\n"
                f"The link works once and expires in {RESET_LINK_MINUTES} minutes.\n"
                "If you didn't ask for this, you can ignore this email; your password stays the same.\n\n"
                "- The Wanderer's Table",
            )
    return jsonify(status="ok", message=(
        "If an active staff account uses that email, a password reset link has been sent. "
        f"It expires in {RESET_LINK_MINUTES} minutes.")), 200


@api.post("/auth/reset-password")
def reset_password():
    """Set a new password with the token from the emailed link: {"token": ..., "password": ...}"""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    token, password = body.get("token"), body.get("password")
    if not isinstance(token, str) or not token:
        return error("Reset token is required.", 400)
    problem = validate_password(password)
    if problem:
        return error(problem, 400)
    if not repo().use_password_reset(hash_reset_token(token), generate_password_hash(password)):
        return error("This reset link is invalid or has expired. Please request a new one.", 400)
    session.clear()
    return jsonify(status="updated", redirect=url_for("pages.login")), 200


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
    email = body.get("email")
    problem = (validate_username(username)
               or (None if isinstance(name, str) and 2 <= len(name.strip()) <= 100
                   else "Name must be 2 to 100 characters.")
               or validate_email(email)
               or validate_password(password))
    if problem:
        return error(problem, 400)
    username, email = username.strip(), email.strip()
    if repo().username_taken(username):
        return error("Username already taken.", 409)
    if repo().email_taken(email):
        return error("That email is already used by another account.", 409)
    employee = repo().create_user(username, name.strip(), generate_password_hash(password), "employee", email)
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


@api.put("/employees/<username>/email")
@api_login_required("admin")
def set_employee_email(username):
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    email = body.get("email")
    problem = validate_email(email)
    if problem:
        return error(problem, 400)
    email = email.strip()
    target = repo().get_user_by_username(username)
    if target is None or target["role"] != "employee":
        return error("Employee not found.", 404)
    if repo().email_taken(email, exclude_id=target["id"]):
        return error("That email is already used by another account.", 409)
    employee = repo().set_employee_email(username, email)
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


def read_photo_upload():
    """Read and check the uploaded 'image' file.
    Returns (data, mime_type, None) or (None, None, error_message)."""
    upload = request.files.get("image")
    if upload is None or not upload.filename:
        return None, None, "Please choose a photo."
    data = upload.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        return None, None, "Photo must be 2 MB or smaller."
    mime = detect_image_type(data)
    if mime is None:
        return None, None, "Photo must be a PNG, JPEG or WebP image."
    return data, mime, None


def validate_item_name(name):
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 80:
        return "Name must be 2 to 80 characters."
    return None


def validate_item_category(category):
    if not isinstance(category, str) or not 2 <= len(category.strip()) <= 40:
        return "Category must be 2 to 40 characters."
    return None


def validate_item_description(description):
    if not isinstance(description, str) or len(description.strip()) > 200:
        return "Description must be text of at most 200 characters."
    return None


def existing_category(name):
    """Return (stored_name, None) if the category exists, else (None, error_message)."""
    found = repo().find_category(name.strip())
    if found is None:
        return None, f"Category '{name.strip()}' doesn't exist. Add it under Categories first."
    return found, None


@api.get("/menu-categories")
@api_login_required("admin")
def list_menu_categories():
    """All categories with how many items each has (admin view)."""
    return jsonify(repo().list_categories()), 200


@api.post("/menu-categories")
@api_login_required("admin")
def create_menu_category():
    """Add a new category: {"name": "Rice Meals"}"""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    name = body.get("name")
    problem = validate_item_category(name)
    if problem:
        return error(problem, 400)
    name = " ".join(name.split())  # tidy extra spaces
    category = repo().create_category(name)
    if category is None:
        return error(f"Category '{name}' already exists.", 409)
    return jsonify(status="created", category=category), 201


@api.patch("/menu-categories/<int:category_id>")
@api_login_required("admin")
def rename_menu_category(category_id):
    """Rename a category: {"name": "Hot Coffee"}. Its items move with it."""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    name = body.get("name")
    problem = validate_item_category(name)
    if problem:
        return error(problem, 400)
    name = " ".join(name.split())
    category, problem = repo().rename_category(category_id, name)
    if problem == "not_found":
        return error("Category not found.", 404)
    if problem == "duplicate":
        return error(f"Category '{name}' already exists.", 409)
    return jsonify(status="updated", category=category), 200


@api.put("/menu-categories/order")
@api_login_required("admin")
def reorder_menu_categories():
    """Set the order categories appear on the menu.
    Body: {"ids": [3, 1, 2]} listing every category id exactly once, first to last."""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    ids = body.get("ids")
    if (not isinstance(ids, list) or not ids
            or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids)):
        return error("ids must be a list of category ids.", 400)
    if not repo().reorder_categories(ids):
        return error("ids must list every category exactly once.", 400)
    return jsonify(status="updated", categories=repo().list_categories()), 200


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

    errors = {}
    for field, problem in (("category", validate_item_category(category)),
                           ("name", validate_item_name(name)),
                           ("description", validate_item_description(description))):
        if problem:
            errors[field] = problem
    if price is None:
        errors["price"] = "Price must be a number from 0 to 100,000."

    image_data, image_type, photo_error = read_photo_upload()
    if photo_error:
        errors["image"] = photo_error

    if "category" not in errors:
        category, problem = existing_category(category)
        if problem:
            errors["category"] = problem

    if errors:
        return error("; ".join(errors.values()), 400, errors=errors)

    item = repo().create_menu_item(category, name, description, price, image_data, image_type)
    return jsonify(status="created", item=item), 201


@api.patch("/menu-items/<int:item_id>")
@api_login_required("admin")
def update_menu_item(item_id):
    """Edit a menu item. Send any of these fields:
    {"name": "...", "category": "...", "description": "...",
     "price": 150, "available": true|false}"""
    body = json_body()
    if body is None:
        return error("Request body must be a JSON object.", 400)
    editable = ("name", "category", "description", "price", "available")
    if not any(k in body for k in editable):
        return error("Send at least one of: " + ", ".join(editable) + ".", 400)

    changes = {}
    for field, check in (("name", validate_item_name),
                         ("category", validate_item_category),
                         ("description", validate_item_description)):
        if field in body:
            problem = check(body[field])
            if problem:
                return error(problem, 400)
            changes[field] = body[field].strip()
    if "category" in changes:
        changes["category"], problem = existing_category(changes["category"])
        if problem:
            return error(problem, 400)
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


@api.put("/menu-items/<int:item_id>/photo")
@api_login_required("admin")
def replace_menu_item_photo(item_id):
    """Replace an item's photo. Send multipart/form-data with an 'image' file
    (PNG/JPEG/WebP, max 2 MB)."""
    data, mime, problem = read_photo_upload()
    if problem:
        return error(problem, 400, errors={"image": problem})
    item = repo().set_menu_item_photo(item_id, data, mime)
    if item is None:
        return error("Menu item not found.", 404)
    return jsonify(status="updated", item=item), 200
