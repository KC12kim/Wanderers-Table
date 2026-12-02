"""HTML pages."""

from itertools import groupby

from flask import Blueprint, abort, redirect, render_template, Response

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
    response.headers["Cache-Control"] = "public, max-age=86400"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@pages.get("/login")
def login():
    user = current_user()
    if user is not None:
        return redirect(dashboard_for(user))
    return render_template("login.html")


@pages.get("/admin")
@page_login_required("admin")
def admin():
    return render_template("dashboard.html", user=current_user(), is_admin=True)


@pages.get("/employee")
@page_login_required("employee")
def employee():
    return render_template("dashboard.html", user=current_user(), is_admin=False)
