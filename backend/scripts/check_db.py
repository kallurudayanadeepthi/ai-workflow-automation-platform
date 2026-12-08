"""Check the PostgreSQL connection settings in backend/.env.

Run from the backend folder:
    python scripts/check_db.py

It connects with DATABASE_URL, prints the server version (never the
password), and creates the separate test database `ai_workflow_test`
if it does not exist yet. Tests use that database, so they can never
wipe your demo data in `ai_workflow`.
"""

import sys
from pathlib import Path

# Make "import app" work when this file is run directly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.exc import ArgumentError, OperationalError  # noqa: E402

from app.config import get_settings  # noqa: E402

TEST_DB = "ai_workflow_test"


def main() -> int:
    raw = get_settings().database_url
    if not raw:
        print("DATABASE_URL is empty. Add it to backend/.env (see .env.example).")
        return 1

    try:
        url = make_url(raw)
    except ArgumentError:
        print("DATABASE_URL is not a valid connection string. Compare it with .env.example.")
        return 1

    print(f"Connecting to {url.render_as_string(hide_password=True)}")
    if url.password and "@" in url.password and "%40" not in raw:
        print("Note: the password contains '@'. Make sure it is written as %40 in DATABASE_URL.")

    try:
        engine = create_engine(url)
        with engine.connect() as conn:
            version = conn.execute(text("SHOW server_version")).scalar()
            database = conn.execute(text("SELECT current_database()")).scalar()
            print(f"OK: connected to database '{database}' on PostgreSQL {version}")
    except OperationalError as exc:
        reason = str(exc.orig).strip().splitlines()[-1] if exc.orig else str(exc)
        print(f"FAILED: {reason}")
        if "password authentication failed" in reason:
            print("Hint: the password in DATABASE_URL is wrong, or an '@' is not written as %40.")
        elif "does not exist" in reason:
            print("Hint: create the database first: psql -U postgres -c \"CREATE DATABASE ai_workflow;\"")
        elif "Connection refused" in reason or "could not connect" in reason:
            print("Hint: is the PostgreSQL service running? Check Windows Services: postgresql-x64-19.")
        return 1

    # CREATE DATABASE cannot run inside a transaction, hence AUTOCOMMIT.
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": TEST_DB}
        ).scalar()
        if exists:
            print(f"OK: test database '{TEST_DB}' already exists")
        else:
            conn.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
            print(f"OK: created test database '{TEST_DB}'")
    return 0


if __name__ == "__main__":
    sys.exit(main())
