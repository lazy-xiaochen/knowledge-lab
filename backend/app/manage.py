import argparse
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.core.errors import Problem
from app.schemas.accounts import Register
from app.services.accounts import register


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage a self-hosted Knowledge Lab instance")
    parser.add_argument("command", choices=["create-user"])
    parser.add_argument("username")
    parser.add_argument("--display-name")
    args = parser.parse_args()
    password = getpass("New account password (at least 12 characters): ")
    if password != getpass("Confirm password: "):
        parser.exit(1, "Passwords do not match.\n")
    try:
        payload = Register(
            username=args.username,
            display_name=args.display_name or args.username,
            password=password,
        )
        with Session(get_engine()) as db:
            user = register(db, payload)
            db.commit()
            parser.exit(0, f"Created account {user.username}.\n")
    except ValidationError:
        parser.exit(1, "Check the username, display name and password length.\n")
    except Problem as error:
        parser.exit(1, f"Could not create account ({error.code}).\n")


if __name__ == "__main__":
    main()
