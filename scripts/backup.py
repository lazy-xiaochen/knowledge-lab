"""Create a consistent PostgreSQL archive or restore it to a new database."""

import argparse
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

DB_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}\Z")


def valid_name(value: str) -> str:
    if not DB_NAME.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "Use lowercase PostgreSQL identifiers (1–63 characters)."
        )
    return value


def run(command: list[str]) -> None:
    subprocess.run(command, check=True)


def check_archive(archive: Path) -> None:
    with archive.open("rb") as file:
        if file.read(5) != b"PGDMP":
            raise ValueError("Use a trusted PostgreSQL custom-format backup.")
    subprocess.run(
        ["pg_restore", "--list", str(archive)], check=True, stdout=subprocess.DEVNULL
    )


def create_backup(source: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError("Backup destination already exists.")
    with NamedTemporaryFile(
        dir=destination.parent, suffix=".partial", delete=False
    ) as handle:
        partial = Path(handle.name)
    try:
        run(
            [
                "pg_dump",
                "--format=custom",
                "--no-password",
                "--no-owner",
                "--no-privileges",
                "--exclude-table-data=public.login_sessions",
                "--exclude-table-data=public.rate_buckets",
                "--file",
                str(partial),
                "--dbname",
                source,
            ]
        )
        check_archive(partial)
        # A hard link publishes the completed archive without replacing any existing file.
        os.link(partial, destination)
    finally:
        partial.unlink(missing_ok=True)


def restore_backup(
    source: str, destination: str, archive: Path, owner: str | None
) -> None:
    if destination == source or destination in {"postgres", "template0", "template1"}:
        raise ValueError("Restore requires a new database with a different name.")
    check_archive(archive)
    owner_options = ["--owner", owner] if owner else []
    run(
        [
            "createdb",
            "--no-password",
            "--template=template0",
            *owner_options,
            destination,
        ]
    )
    role_options = ["--role", owner] if owner else []
    run(
        [
            "pg_restore",
            "--no-password",
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            *role_options,
            "--dbname",
            destination,
            str(archive),
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        required=True,
        type=valid_name,
        help="Current Knowledge Lab database",
    )
    modes = parser.add_subparsers(required=True, dest="mode")
    backup = modes.add_parser("create")
    backup.add_argument("archive", type=Path)
    restore = modes.add_parser("restore")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--new-database", required=True, type=valid_name)
    restore.add_argument("--owner", type=valid_name)
    args = parser.parse_args()
    try:
        if args.mode == "create":
            create_backup(args.source, args.archive)
        else:
            restore_backup(args.source, args.new_database, args.archive, args.owner)
    except subprocess.CalledProcessError as error:
        parser.exit(
            error.returncode,
            "Database tool failed. Check its output before retrying.\n",
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
