"""HTML pages."""

from itertools import groupby

import hashlib

from flask import Blueprint, Response, abort, make_response, redirect, render_template, request

from .auth import current_user, dashboard_for, page_login_required, repo

pages = Blueprint("pages", __name__)


@pages.get("/")
def home():
    return render_template("home.html", active="home")


@pages.get("/menu")
def menu():
    items = repo().list_menu()
    categories = [(cat, list(group)) for cat, group in groupby(items, key=lambda i: i["category"])]
    return render_template("menu.html", active="menu", categories=categories)


@pages.get("/menu-images/<int:item_id>")
def menu_image(item_id):
    """Serve a menu photo that the admin uploaded (stored in the database)."""
    found = repo().get_menu_image(item_id)
    if found is None:
        abort(404)
    data, mime = found
    response = Response(data, mimetype=mime)
    # Browsers re-check with the ETag each time, so a replaced photo shows up
    # immediately, while an unchanged photo is answered with a tiny 304.
    response.set_etag(hashlib.md5(data).hexdigest())
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response.make_conditional(request)


@pages.get("/login")
def login():
    user = current_user()
    if user is not None:
        return redirect(dashboard_for(user))
    return render_template("login.html")


@pages.get("/reset-password")
def reset_password():
    """Page the emailed "Forgot password" link opens."""
    from .api import hash_reset_token

    token = request.args.get("token", "")
    username = repo().get_password_reset_user(hash_reset_token(token)) if token else None
    response = make_response(render_template("reset_password.html", token=token, username=username))
    # keep the token out of Referer headers and caches
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@pages.get("/admin")
@page_login_required("admin")
def admin():
    return render_template("dashboard.html", user=current_user(), is_admin=True)


@pages.get("/employee")
@page_login_required("employee")
def employee():
    return render_template("dashboard.html", user=current_user(), is_admin=False)
