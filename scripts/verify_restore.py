"""Compare actual table data after a test restore without exposing row contents."""

from __future__ import annotations

import argparse
import hashlib
import sys

import psycopg
from bootstrap_db import read_environment
from psycopg import sql


def fingerprint(connection: psycopg.Connection, table: str) -> tuple[int, str]:
    digest = hashlib.sha256()
    count = 0
    query = sql.SQL("SELECT row_to_json(t)::text FROM {} t ORDER BY row_to_json(t)::text").format(
        sql.Identifier("public", table)
    )
    with connection.cursor(name=f"hash_{table}") as cursor:
        cursor.execute(query)
        for (row,) in cursor:
            digest.update(row.encode("utf-8"))
            digest.update(b"\n")
            count += 1
    return count, digest.hexdigest()


def verify(source: str, target: str) -> bool:
    values = read_environment()
    if target != "restore_swiss_krono_vits" or target == source:
        raise ValueError("Use the separate restore_swiss_krono_vits database.")
    options = {
        "user": values["DB_USER"],
        "password": values["DB_PASSWORD"],
        "host": values["DB_HOST"],
        "port": values.get("DB_PORT", "5432"),
        "connect_timeout": 10,
    }
    with psycopg.connect(dbname=source, **options) as original:
        with psycopg.connect(dbname=target, **options) as restored:
            for connection in (original, restored):
                connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            tables_query = (
                "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
            )
            tables = [row[0] for row in original.execute(tables_query)]
            restored_tables = [row[0] for row in restored.execute(tables_query)]
            if not tables or tables != restored_tables:
                print("Table list mismatch or empty source.")
                return False
            success = True
            for table in tables:
                before = fingerprint(original, table)
                after = fingerprint(restored, table)
                matches = before == after
                success = success and matches
                print(f"{table}: rows={before[0]}, restored={after[0]}, match={matches}")
            return success


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default="swiss_krono_vits")
    parser.add_argument("--target", default="restore_swiss_krono_vits")
    args = parser.parse_args()
    try:
        matches = verify(args.source, args.target)
    except psycopg.Error, ValueError, OSError:
        print(
            "Verification failed; check local database settings and permissions.", file=sys.stderr
        )
        sys.exit(1)
    print("Data integrity verified." if matches else "Data integrity mismatch.")
    sys.exit(0 if matches else 1)
