"""The Wanderer's Table - Flask application factory."""

import os
from datetime import timedelta

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

SITE_THEMES = ("green", "cream")


def create_app(repo=None, config=None, mailer=None):
    load_dotenv()
    app = Flask(__name__, static_folder="../static", template_folder="../templates")

    is_production = os.environ.get("RENDER") is not None or os.environ.get("FLASK_ENV") == "production"
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=is_production,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=3 * 1024 * 1024,  # menu photo uploads (2 MB photo + form fields)
        JSON_SORT_KEYS=False,
    )
    if config:
        app.config.update(config)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Add it to .env (local) or Render environment variables.")

    if repo is None:
        from .repository import PostgresRepository

        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL is not set. Use your Supabase connection string.")
        repo = PostgresRepository(database_url)
    app.extensions["repo"] = repo

    if mailer is None:
        from .mailer import mailer_from_env

        mailer = mailer_from_env()
    app.extensions["mailer"] = mailer

    # Render sits behind a proxy; trust its X-Forwarded-* headers so
    # request.scheme is https and secure cookies work.
    if is_production:
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # Site color theme: "green" or "cream" (see static/css/theme.css).
    site_theme = (app.config.get("SITE_THEME") or os.environ.get("SITE_THEME") or "green").strip().lower()
    if site_theme not in SITE_THEMES:
        app.logger.warning("Unknown SITE_THEME %r; using 'green'.", site_theme)
        site_theme = "green"
    app.config["SITE_THEME"] = site_theme

    @app.context_processor
    def inject_theme():
        return {"site_theme": app.config["SITE_THEME"]}

    from .api import api
    from .pages import pages

    app.register_blueprint(api)
    app.register_blueprint(pages)

    @app.errorhandler(HTTPException)
    def handle_http_error(err):
        if request.path.startswith("/api/"):
            return jsonify(status="error", message=err.description), err.code
        return render_template("error.html", code=err.code, message=err.description), err.code

    @app.errorhandler(Exception)
    def handle_unexpected(err):
        app.logger.exception("Unhandled error")
        if request.path.startswith("/api/"):
            return jsonify(status="error", message="Internal server error."), 500
        return render_template("error.html", code=500, message="Something went wrong."), 500

    return app
