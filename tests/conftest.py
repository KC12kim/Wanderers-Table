import os
import sys

import pytest
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cafe import create_app  # noqa: E402
from fake_repo import FakeRepository  # noqa: E402


@pytest.fixture
def repo():
    r = FakeRepository()
    r.create_user("admin", "Admin User", generate_password_hash("adminpass1"), "admin")
    r.create_user("staff", "Staff User", generate_password_hash("staffpass1"), "employee", "staff@example.com")
    return r


class FakeMailer:
    def __init__(self):
        self.sent = []  # (to, subject, text)

    def send(self, to, subject, text):
        self.sent.append((to, subject, text))


@pytest.fixture
def mailer():
    return FakeMailer()


@pytest.fixture
def app(repo, mailer):
    return create_app(repo=repo, mailer=mailer, config={"SECRET_KEY": "test-secret", "TESTING": True})


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})
