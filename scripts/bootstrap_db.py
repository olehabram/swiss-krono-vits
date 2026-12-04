"""Provision only this project's databases; prompt for the admin password locally."""

from __future__ import annotations

import getpass
import os
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
APP_USER = "swiss_krono_app"
APP_DB = "swiss_krono_vits"
DATABASES = (APP_DB, f"test_{APP_DB}", f"load_{APP_DB}", f"restore_{APP_DB}")


def read_environment() -> dict[str, str]:
    values = {}
    for raw_line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError("Invalid .env line; use KEY=value syntax.")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def protect_file(path: Path) -> None:
    """Restrict a newly created secret file to its owner and Windows SYSTEM."""
    if os.name != "nt":
        path.chmod(0o600)
        return
    identity = (
        subprocess.run(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"],
            check=True,
            capture_output=True,
            text=True,
        )
        .stdout.strip()
        .split(",")[-1]
        .strip('"')
    )
    subprocess.run(
        [
            "icacls.exe",
            str(path),
            "/inheritance:r",
            "/grant:r",
            f"*{identity}:(F)",
            "*S-1-5-18:(F)",
        ],
        check=True,
        capture_output=True,
    )


def write_new_environment(values: dict[str, str]) -> None:
    # Exclusive creation prevents replacement of the user's existing settings.
    with ENV_PATH.open("x", encoding="utf-8", newline="\n") as stream:
        protect_file(ENV_PATH)
        stream.write("# Local secrets. Do not commit or share this file.\n")
        stream.writelines(f"{key}={value}\n" for key, value in values.items())


def provision() -> None:
    existing_env = ENV_PATH.exists()
    values = (
        read_environment()
        if existing_env
        else {
            "DJANGO_SECRET_KEY": secrets.token_hex(48),
            "DJANGO_DEBUG": "True",
            "DB_NAME": APP_DB,
            "DB_USER": APP_USER,
            "DB_PASSWORD": secrets.token_hex(32),
            "DB_HOST": "127.0.0.1",
            "DB_PORT": "5432",
            "DB_TEST_NAME": f"test_{APP_DB}",
        }
    )
    if values.get("DB_NAME") != APP_DB or values.get("DB_USER") != APP_USER:
        raise ValueError("This helper only manages swiss_krono_vits / swiss_krono_app.")
    if not values.get("DB_PASSWORD") or not values.get("DJANGO_SECRET_KEY"):
        raise ValueError("Existing .env lacks DB_PASSWORD or DJANGO_SECRET_KEY.")
    if values.get("DB_HOST") not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("This helper only manages the local PostgreSQL server.")

    print("Enter the existing postgres password locally. Input is hidden.")
    admin_password = getpass.getpass("PostgreSQL postgres password: ")
    connection_options = {
        "host": values["DB_HOST"],
        "port": values.get("DB_PORT", "5432"),
        "connect_timeout": 10,
    }
    with psycopg.connect(
        **connection_options,
        dbname="postgres",
        user="postgres",
        password=admin_password,
        autocommit=True,
    ) as connection:
        admin_password = None
        role = connection.execute(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
            "FROM pg_roles WHERE rolname = %s",
            (APP_USER,),
        ).fetchone()
        databases = dict(
            connection.execute(
                "SELECT datname, pg_get_userbyid(datdba) FROM pg_database WHERE datname = ANY(%s)",
                (list(DATABASES),),
            ).fetchall()
        )
        if not existing_env and (role is not None or databases):
            raise ValueError(
                "Project role/database already exists, but .env is missing. "
                "Restore your local .env; no existing passwords or data were changed."
            )
        if role is not None and any(role):
            raise ValueError("Existing application role has elevated privileges; refusing reuse.")
        if any(owner != APP_USER for owner in databases.values()):
            raise ValueError("A project database belongs to another role; refusing reuse.")
        if role is not None:
            # Verify the stored credential before creating or touching any other object.
            with psycopg.connect(
                **connection_options,
                dbname=APP_DB if APP_DB in databases else "postgres",
                user=APP_USER,
                password=values["DB_PASSWORD"],
            ):
                pass
        if not existing_env:
            write_new_environment(values)
        if role is None:
            connection.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} "
                    "NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
                ).format(sql.Identifier(APP_USER), sql.Literal(values["DB_PASSWORD"]))
            )
        for database in DATABASES:
            if database not in databases:
                connection.execute(
                    sql.SQL(
                        "CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0"
                    ).format(sql.Identifier(database), sql.Identifier(APP_USER))
                )
                # Only the dedicated owner and administrators need project DB access.
                connection.execute(
                    sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(
                        sql.Identifier(database)
                    )
                )
                print(f"Created database: {database}")
    with psycopg.connect(
        **connection_options,
        dbname=APP_DB,
        user=APP_USER,
        password=values["DB_PASSWORD"],
    ) as connection:
        connection.execute("SELECT 1")
    print("Database setup verified. Existing data and passwords were preserved.")
    print("Next: .\\.venv\\Scripts\\python.exe manage.py migrate")


if __name__ == "__main__":
    try:
        provision()
    except (psycopg.Error, ValueError, OSError, subprocess.CalledProcessError) as exc:
        # Do not print SQL/connection details because they may contain credentials.
        if isinstance(exc, ValueError):
            print(str(exc), file=sys.stderr)
        else:
            print(
                f"Setup failed ({type(exc).__name__}). Check the local password, "
                "PostgreSQL service, and file permissions. No secrets were printed.",
                file=sys.stderr,
            )
        sys.exit(1)
