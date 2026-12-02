"""Create a staff account (admin or employee) in the Supabase database.

Usage (from the project folder, with .env filled in):
    python scripts/create_user.py admin   <username> "<Full Name>"
    python scripts/create_user.py employee <username> "<Full Name>"

You will be asked for the password (it is not shown or saved in shell history).
"""

import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

from cafe.api import MIN_PASSWORD, validate_username
from cafe.repository import PostgresRepository


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("admin", "employee"):
        print(__doc__)
        sys.exit(1)
    role, username, name = sys.argv[1], sys.argv[2].strip(), sys.argv[3].strip()

    problem = validate_username(username)
    if problem:
        sys.exit(problem)
    if len(name) < 2:
        sys.exit("Name must be at least 2 characters.")

    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD:
        sys.exit(f"Password must be at least {MIN_PASSWORD} characters.")
    if password != getpass.getpass("Confirm password: "):
        sys.exit("Passwords do not match.")

    load_dotenv()
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

    repo = PostgresRepository(database_url)
    if repo.username_taken(username):
        sys.exit(f"Username '{username}' already exists.")
    repo.create_user(username, name, generate_password_hash(password), role)
    print(f"Created {role} account '{username}'.")


if __name__ == "__main__":
    main()
