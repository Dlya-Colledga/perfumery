"""Create a real store owner without inserting demo catalog, orders, or customers.

Usage: uv run python -m scripts.create_admin --email chyngyz@gmail.com
The password is entered locally and never passed as a shell argument.
"""

import argparse
import getpass

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import User


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an ÉLIXIR owner account")
    parser.add_argument("--email", required=True, help="Administrator email")
    args = parser.parse_args()

    email = args.email.strip().lower()
    if len(email) > 254 or "@" not in email or any(ch.isspace() for ch in email):
        parser.error("Invalid email address")

    with SessionLocal() as db:
        if db.scalar(select(User.id).where(User.email == email)) is not None:
            parser.error("Email already exists; nothing was changed")

    password = getpass.getpass("New administrator password (12+ characters): ")
    if len(password) < 12:
        parser.error("Password must have at least 12 characters")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        parser.error("Passwords do not match")

    with SessionLocal.begin() as db:
        if db.scalar(select(User.id).where(User.email == email)) is not None:
            parser.error("Email already exists; nothing was changed")
        db.add(
            User(
                email=email,
                password_hash=hash_password(password),
                first_name=email.split("@", 1)[0],
                last_name="",
                role="admin",
                admin_role="owner",
                is_active=True,
            )
        )
    print(f"Created ÉLIXIR owner: {email}")


if __name__ == "__main__":
    main()
