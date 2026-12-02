"""Reset the password of an existing staff account (admin or employee).

Usage (from the project folder, with .env filled in):
    python scripts/reset_password.py <username>

You will be asked for the new password (it is not shown while you type).
"""

import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

from cafe.api import MIN_PASSWORD
from cafe.repository import PostgresRepository


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    username = sys.argv[1].strip()

    load_dotenv()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

    repo = PostgresRepository(database_url)
    user = repo.get_user_by_username(username)
    if user is None:
        sys.exit(f"No account named '{username}'. Usernames are case-sensitive.")

    password = getpass.getpass("New password: ")
    if len(password) < MIN_PASSWORD:
        sys.exit(f"Password must be at least {MIN_PASSWORD} characters.")
    if password != getpass.getpass("Confirm new password: "):
        sys.exit("Passwords do not match. Nothing was changed.")

    repo.update_user_field(user["id"], "password_hash", generate_password_hash(password))
    print(f"Password updated for {user['role']} '{username}'.")


if __name__ == "__main__":
    main()
