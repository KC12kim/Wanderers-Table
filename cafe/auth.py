"""Session-based login helpers for staff (admins and employees)."""

from functools import wraps

from flask import current_app, g, jsonify, redirect, session, url_for


def repo():
    return current_app.extensions["repo"]


def current_user():
    """The logged-in staff user (re-read from the DB on each request so a
    deactivated account or changed role takes effect immediately)."""
    if "user" not in g:
        user_id = session.get("user_id")
        user = repo().get_user(user_id) if user_id is not None else None
        if user is not None and not user.get("active", True):
            user = None  # deactivated accounts are logged out immediately
        if user is None and user_id is not None:
            session.clear()
        g.user = user
    return g.user


def public_user(user):
    return {"username": user["username"], "name": user["name"],
            "email": user.get("email"), "role": user["role"]}


def dashboard_for(user):
    return url_for("pages.admin") if user["role"] == "admin" else url_for("pages.employee")


def api_login_required(*roles):
    """Protect an API route: 401 if not logged in, 403 if wrong role."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return jsonify(status="error", message="Login required."), 401
            if roles and user["role"] not in roles:
                return jsonify(status="error", message="You do not have permission to do that."), 403
            return view(*args, **kwargs)

        return wrapper

    return decorator


def page_login_required(role):
    """Protect a page: redirect to login, or to the user's own dashboard."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return redirect(url_for("pages.login"))
            if user["role"] != role:
                return redirect(dashboard_for(user))
            return view(*args, **kwargs)

        return wrapper

    return decorator
