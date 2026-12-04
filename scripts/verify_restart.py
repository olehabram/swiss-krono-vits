"""Read-only persistence check across restart of an owned server on port 8002."""

from __future__ import annotations

import errno
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

import psycopg
from dotenv import dotenv_values
from verify_restore import fingerprint

ROOT = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
PORT = 8002
URL = f"http://{HOST}:{PORT}/accounts/login/"
TABLES = (
    "swiss_krono_vits_issuerequest",
    "swiss_krono_vits_location",
    "swiss_krono_vits_operation",
    "swiss_krono_vits_pallet",
)


def configuration():
    values = dotenv_values(ROOT / ".env", encoding="utf-8-sig")
    keys = ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT", "DJANGO_SECRET_KEY")
    resolved = {key: os.environ.get(key, values.get(key)) for key in keys}
    if not all(resolved.values()):
        raise ValueError("Missing local project configuration.")
    if resolved["DB_NAME"] != "swiss_krono_vits":
        raise ValueError("This check only reads the primary swiss_krono_vits database.")
    if resolved["DB_HOST"] not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("This check only reads local PostgreSQL.")
    if resolved["DB_USER"].lower() == "postgres":
        raise ValueError("Use the application's non-superuser database role.")
    return resolved


def assert_port_available():
    """Probe without stopping or otherwise modifying any existing listener."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(5)
        result = probe.connect_ex((HOST, PORT))
        if result == 0:
            raise RuntimeError("Port 8002 is occupied; no process was stopped.")
        if result not in {errno.ECONNREFUSED, 10061}:
            raise RuntimeError(
                f"Port 8002 is unavailable (probe {result}); no process was stopped."
            )
        # A closed server can leave TIME_WAIT sockets on Windows. Exclusive bind probes would
        # mistake those for a listener and reject a valid immediate restart. Django's own bind
        # remains authoritative; an occupied non-listening socket makes that child fail safely.


def snapshot(values):
    # A fresh read-only snapshot each time is essential: reusing one REPEATABLE READ snapshot
    # across both server runs would conceal changes and make this check meaningless.
    with psycopg.connect(
        dbname=values["DB_NAME"],
        user=values["DB_USER"],
        password=values["DB_PASSWORD"],
        host=values["DB_HOST"],
        port=values["DB_PORT"],
        connect_timeout=10,
        options="-c default_transaction_read_only=on -c statement_timeout=15000",
    ) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        is_superuser = connection.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]
        if is_superuser:
            raise ValueError("The application database role must not be a superuser.")
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname='public' "
                "AND starts_with(tablename, 'swiss_krono_vits_') ORDER BY tablename"
            )
        ]
        if tables != list(TABLES):
            raise ValueError("Expected migrated swiss_krono_vits tables were not found.")
        result = {}
        for table in tables:
            count, digest = fingerprint(connection, table)
            result[table] = {"rows": count, "sha256": digest}
        if result["swiss_krono_vits_pallet"]["rows"] == 0:
            raise ValueError("No pallets to verify; prepare demonstration data first.")
        return result


def wait_for_login(process, timeout=25):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("The owned Django server stopped before becoming ready.")
        try:
            with opener.open(URL, timeout=1) as response:
                if response.status == 200:
                    # The process must still be alive after responding; no unrelated process is
                    # ever selected or terminated by port, name, or enumeration.
                    time.sleep(0.1)
                    if process.poll() is None:
                        return response.status
        except HTTPError as exc:
            raise RuntimeError("The login page returned an unsuccessful HTTP status.") from exc
        except URLError, TimeoutError, ConnectionError:
            pass
        time.sleep(0.1)
    raise RuntimeError("Timed out waiting for the owned server's login page.")


def stop_owned(process):
    if process.poll() is None:
        if os.name == "nt":
            # The Windows venv redirector can own a second Python process. Stop this exact
            # still-running Popen process and its descendants, never a process found by port/name.
            stopped = subprocess.run(
                ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if stopped.returncode != 0 and process.poll() is None:
                process.terminate()
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def server_snapshot(values, log_path):
    assert_port_available()
    environment = os.environ.copy()
    environment.update(values)
    environment["DJANGO_DEBUG"] = "false"
    environment["PYTHONUNBUFFERED"] = "1"
    # Even an unexpected server-side database write is refused for this verification process.
    environment["PGOPTIONS"] = "-c default_transaction_read_only=on"
    started = time.monotonic()
    with log_path.open("x", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "manage.py"), "runserver", f"{HOST}:{PORT}", "--noreload"],
            cwd=ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            status = wait_for_login(process)
            data = snapshot(values)
            return {
                "http_status": status,
                "server_pid": process.pid,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "tables": data,
            }
        finally:
            stop_owned(process)


def verify():
    values = configuration()
    assert_port_available()
    local = ROOT / "local"
    local.mkdir(exist_ok=True)
    run_id = f"{os.getpid()}-{time.time_ns()}"
    before = server_snapshot(values, local / f"restart-{run_id}-before.log")
    after = server_snapshot(values, local / f"restart-{run_id}-after.log")
    unchanged = before["tables"] == after["tables"]
    result = {
        "check": "owned_django_server_restart",
        "database": values["DB_NAME"],
        "port": PORT,
        "read_only": True,
        "server_processes_distinct": before["server_pid"] != after["server_pid"],
        "before": before,
        "after": after,
        "data_unchanged": unchanged,
    }
    path = local / "restart-verification.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"First start: HTTP {before['http_status']}; restart: HTTP {after['http_status']}.")
    for table, original in before["tables"].items():
        same = original == after["tables"][table]
        print(f"{table}: rows={original['rows']}, fingerprint_unchanged={same}")
    print("Read-only restart verification passed." if unchanged else "Data changed during check.")
    print("Report: local/restart-verification.json; owned servers stopped; port 8000 untouched.")
    return unchanged


if __name__ == "__main__":
    try:
        passed = verify()
    except (psycopg.Error, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        # Never echo exceptions that could contain connection strings or local secret values.
        print(
            "Restart verification failed. Check .env access, PostgreSQL, port 8002, "
            "and ignored local/restart-*.log files. No unrelated process was stopped.",
            file=sys.stderr,
        )
        if isinstance(error, (ValueError, RuntimeError)):
            # These messages are authored above and never contain database credentials.
            print(str(error), file=sys.stderr)
        else:
            print(f"Failure category: {type(error).__name__}.", file=sys.stderr)
        sys.exit(1)
    sys.exit(0 if passed else 1)
