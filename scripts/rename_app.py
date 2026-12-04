"""Upgrade the original local app name without recreating tables or credentials.

Run with --database <project database> to inspect; add --apply to commit the
transaction after making a backup and stopping application processes. Legacy
names remain here deliberately so archives made before the rename can be upgraded.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass

import psycopg
from bootstrap_db import APP_USER, DATABASES, read_environment
from psycopg import sql

OLD_LABEL = "warehouse"
NEW_LABEL = "swiss_krono_vits"
MODELS = ("issuerequest", "location", "operation", "pallet")
OLD_TABLES = {f"{OLD_LABEL}_{model}" for model in MODELS}
NEW_TABLES = {f"{NEW_LABEL}_{model}" for model in MODELS}
OLD_INDEX = "warehouse_p_state_5a4837_idx"
NEW_INDEX = "skv_pallet_state_position_idx"


@dataclass(frozen=True)
class Relation:
    oid: int
    name: str
    kind: str


@dataclass(frozen=True)
class Constraint:
    oid: int
    table_oid: int
    table_name: str
    name: str
    kind: str
    index_oid: int


@dataclass(frozen=True)
class Plan:
    state: str
    relations: tuple[Relation, ...]
    constraints: tuple[Constraint, ...]
    sequences: tuple[Relation, ...]


def renamed_identifier(name: str) -> str:
    if name == OLD_INDEX:
        return NEW_INDEX
    if not name.isascii():
        raise ValueError("Unexpected non-ASCII legacy identifier; inspect manually.")
    renamed = name.replace(OLD_LABEL, NEW_LABEL)
    if len(renamed) > 63:
        suffix = hashlib.sha256(renamed.encode("ascii")).hexdigest()[:8]
        renamed = f"{renamed[:54]}_{suffix}"
    return renamed


def relations(connection: psycopg.Connection) -> tuple[Relation, ...]:
    return tuple(
        Relation(*row)
        for row in connection.execute(
            "SELECT c.oid, c.relname, c.relkind FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' ORDER BY c.oid"
        )
    )


def constraints(connection: psycopg.Connection) -> tuple[Constraint, ...]:
    return tuple(
        Constraint(*row)
        for row in connection.execute(
            "SELECT k.oid, k.conrelid, c.relname, k.conname, k.contype, k.conindid "
            "FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' ORDER BY k.oid"
        )
    )


def inspect(connection: psycopg.Connection) -> Plan:
    catalog = relations(connection)
    checks = constraints(connection)
    tables = {item.name for item in catalog if item.kind in {"r", "p"}}
    if not {"django_migrations", "django_content_type", "auth_user"} <= tables:
        raise ValueError("Expected migrated Django database was not found.")
    legacy_tables = {name for name in tables if OLD_LABEL in name}
    current_tables = {name for name in tables if name.startswith(f"{NEW_LABEL}_")}
    if legacy_tables == OLD_TABLES and not current_tables:
        state, label, app_tables = "legacy", OLD_LABEL, OLD_TABLES
    elif current_tables == NEW_TABLES and not legacy_tables:
        state, label, app_tables = "current", NEW_LABEL, NEW_TABLES
    else:
        raise ValueError("Mixed, missing, or unexpected application tables; refusing upgrade.")

    migration_rows = connection.execute(
        "SELECT app, name FROM django_migrations WHERE app = ANY(%s) ORDER BY app, name",
        ([OLD_LABEL, NEW_LABEL],),
    ).fetchall()
    if migration_rows != [(label, "0001_initial")]:
        raise ValueError("Expected exactly the original app migration; inspect manually.")
    content_types = connection.execute(
        "SELECT app_label, model FROM django_content_type "
        "WHERE app_label = ANY(%s) ORDER BY app_label, model",
        ([OLD_LABEL, NEW_LABEL],),
    ).fetchall()
    if content_types != [(label, model) for model in MODELS]:
        raise ValueError("Unexpected or colliding app content types; refusing upgrade.")

    app_oids = {item.oid for item in catalog if item.name in app_tables}
    index_owners = dict(connection.execute("SELECT indexrelid, indrelid FROM pg_index").fetchall())
    sequence_owners = dict(
        connection.execute(
            "SELECT d.objid, d.refobjid FROM pg_depend d "
            "JOIN pg_class c ON c.oid = d.objid "
            "WHERE c.relkind = 'S' AND d.classid = 'pg_class'::regclass "
            "AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')"
        ).fetchall()
    )
    legacy_relations = tuple(item for item in catalog if OLD_LABEL in item.name)
    legacy_checks = tuple(item for item in checks if OLD_LABEL in item.name)
    if state == "current" and (legacy_relations or legacy_checks):
        raise ValueError("Partially renamed schema found; inspect manually.")
    for item in legacy_relations:
        owned_table = item.kind in {"r", "p"} and item.oid in app_oids
        owned_index = item.kind in {"i", "I"} and index_owners.get(item.oid) in app_oids
        owned_sequence = item.kind == "S" and sequence_owners.get(item.oid) in app_oids
        if not (owned_table or owned_index or owned_sequence):
            raise ValueError("A legacy-named object is outside the four app tables.")
    if any(item.table_oid not in app_oids for item in legacy_checks):
        raise ValueError("A legacy-named constraint is outside the four app tables.")

    expected_index = OLD_INDEX if state == "legacy" else NEW_INDEX
    if not any(item.name == expected_index and item.kind == "i" for item in catalog):
        raise ValueError("Expected explicit pallet state index was not found.")
    # Renaming a primary/unique/exclusion constraint also renames its backing index.
    backing_names = {
        item.index_oid: renamed_identifier(item.name)
        for item in legacy_checks
        if item.kind in {"p", "u", "x"} and item.index_oid
    }
    final_relation_names = [
        backing_names.get(
            item.oid,
            renamed_identifier(item.name) if OLD_LABEL in item.name else item.name,
        )
        for item in catalog
    ]
    if len(set(final_relation_names)) != len(final_relation_names):
        raise ValueError("Renamed relation names would collide; no changes were made.")
    final_check_names = [
        (
            item.table_oid,
            renamed_identifier(item.name) if OLD_LABEL in item.name else item.name,
        )
        for item in checks
    ]
    if len(set(final_check_names)) != len(final_check_names):
        raise ValueError("Renamed constraint names would collide; no changes were made.")
    app_sequences = tuple(
        item for item in catalog if item.kind == "S" and sequence_owners.get(item.oid) in app_oids
    )
    if len(app_sequences) != len(MODELS):
        raise ValueError("Expected four owned identity sequences; inspect manually.")
    return Plan(state, catalog, checks, app_sequences)


def snapshot(connection: psycopg.Connection, plan: Plan) -> dict:
    """Hash every public table, normalizing only the two permitted label changes."""
    result = {}
    for relation in plan.relations:
        if relation.kind not in {"r", "p"}:
            continue
        name = relation.name
        columns = [
            row[0]
            for row in connection.execute(
                "SELECT attname FROM pg_attribute "
                "WHERE attrelid = %s AND attnum > 0 AND NOT attisdropped ORDER BY attnum",
                (relation.oid,),
            )
        ]
        label_column = {"django_migrations": "app", "django_content_type": "app_label"}.get(name)
        selected = []
        for column in columns:
            if column == label_column:
                selected.append(
                    sql.SQL("CASE WHEN {} = {} THEN {} ELSE {} END AS {}").format(
                        sql.Identifier(column),
                        sql.Literal(OLD_LABEL),
                        sql.Literal(NEW_LABEL),
                        sql.Identifier(column),
                        sql.Identifier(column),
                    )
                )
            else:
                selected.append(sql.Identifier(column))
        query = sql.SQL(
            "SELECT row_to_json(t)::text FROM (SELECT {} FROM {}) t ORDER BY row_to_json(t)::text"
        ).format(sql.SQL(", ").join(selected), sql.Identifier("public", name))
        digest, count = hashlib.sha256(), 0
        with connection.cursor(name=f"rename_snapshot_{relation.oid}") as cursor:
            cursor.execute(query)
            for (row,) in cursor:
                digest.update(row.encode("utf-8"))
                digest.update(b"\n")
                count += 1
        # OIDs verify these are the very same tables, not recreated copies.
        result[("table", relation.oid)] = (tuple(columns), count, digest.digest())
    for sequence in plan.sequences:
        result[("sequence", sequence.oid)] = connection.execute(
            sql.SQL("SELECT last_value, is_called FROM {}").format(
                sql.Identifier("public", sequence.name)
            )
        ).fetchone()
    return result


def execute_plan(connection: psycopg.Connection, plan: Plan) -> None:
    for item in plan.constraints:
        if OLD_LABEL in item.name:
            connection.execute(
                sql.SQL("ALTER TABLE {} RENAME CONSTRAINT {} TO {}").format(
                    sql.Identifier("public", item.table_name),
                    sql.Identifier(item.name),
                    sql.Identifier(renamed_identifier(item.name)),
                )
            )
    # Read again: backing indexes already changed with their constraints.
    for item in relations(connection):
        if OLD_LABEL not in item.name:
            continue
        kind = {"r": "TABLE", "p": "TABLE", "i": "INDEX", "I": "INDEX", "S": "SEQUENCE"}[item.kind]
        connection.execute(
            sql.SQL("ALTER {} {} RENAME TO {}").format(
                sql.SQL(kind),
                sql.Identifier("public", item.name),
                sql.Identifier(renamed_identifier(item.name)),
            )
        )
    connection.execute(
        "UPDATE django_migrations SET app = %s WHERE app = %s", (NEW_LABEL, OLD_LABEL)
    )
    connection.execute(
        "UPDATE django_content_type SET app_label = %s WHERE app_label = %s",
        (NEW_LABEL, OLD_LABEL),
    )


def upgrade(connection: psycopg.Connection, *, apply: bool) -> str:
    """Caller owns the transaction; exceptions must roll it back."""
    connection.execute("SET LOCAL lock_timeout = '5s'")
    connection.execute("SET LOCAL statement_timeout = '120s'")
    connection.execute("SELECT pg_advisory_xact_lock(1936942697, 1802661477)")
    catalog = relations(connection)
    if not catalog:
        return "Empty public schema verified; run Django migrate to create the renamed app."
    if apply:
        table_names = sorted(item.name for item in catalog if item.kind in {"r", "p"})
        if table_names:
            connection.execute(
                sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
                    sql.SQL(", ").join(sql.Identifier("public", name) for name in table_names)
                )
            )
    plan = inspect(connection)
    before = snapshot(connection, plan)
    if plan.state == "current":
        return "Already current; schema, app metadata, and all public table data verified."
    renamed_relations = sum(OLD_LABEL in item.name for item in plan.relations)
    renamed_checks = sum(OLD_LABEL in item.name for item in plan.constraints)
    if not apply:
        return (
            f"Validated legacy schema: {renamed_relations} relations and "
            f"{renamed_checks} constraints to rename; all table data read successfully. "
            "Dry run only. Make a backup, stop the app, then add --apply."
        )
    execute_plan(connection, plan)
    after_plan = inspect(connection)
    if after_plan.state != "current" or before != snapshot(connection, after_plan):
        raise ValueError("Data or sequence preservation check failed; transaction rolled back.")
    # Check constraint identities and backing references as well as their names.
    before_checks = {
        (item.oid, item.table_oid, item.kind, item.index_oid) for item in plan.constraints
    }
    after_checks = {
        (item.oid, item.table_oid, item.kind, item.index_oid) for item in after_plan.constraints
    }
    if before_checks != after_checks:
        raise ValueError("Constraint preservation check failed; transaction rolled back.")
    return (
        "Rename verified: the same tables, rows, identities, sequences, users, password "
        "hashes, permissions, and migration timestamps were preserved."
    )


def run(database: str, *, apply: bool) -> str:
    if database not in DATABASES:
        raise ValueError("Only this project's four existing databases are supported.")
    values = read_environment()
    if values.get("DB_USER") != APP_USER:
        raise ValueError("Use the dedicated project database role.")
    if values.get("DB_HOST") not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("This upgrade is restricted to local PostgreSQL.")
    with psycopg.connect(
        dbname=database,
        user=APP_USER,
        password=values["DB_PASSWORD"],
        host=values["DB_HOST"],
        port=values.get("DB_PORT", "5432"),
        connect_timeout=10,
    ) as connection:
        connection.execute(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ" + ("" if apply else " READ ONLY")
        )
        owner, elevated = connection.execute(
            "SELECT pg_get_userbyid(d.datdba), r.rolsuper OR r.rolcreatedb OR r.rolcreaterole "
            "OR r.rolreplication OR r.rolbypassrls FROM pg_database d "
            "JOIN pg_roles r ON r.rolname = current_user WHERE d.datname = current_database()"
        ).fetchone()
        if owner != APP_USER or elevated:
            raise ValueError("Unexpected ownership or elevated role; refusing upgrade.")
        result = upgrade(connection, apply=apply)
    # Print success only after the context manager commits successfully.
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", choices=DATABASES, required=True)
    parser.add_argument("--apply", action="store_true")
    arguments = parser.parse_args()
    try:
        print(run(arguments.database, apply=arguments.apply))
    except (psycopg.Error, ValueError, OSError, KeyError) as error:
        print("App rename failed; this invocation committed no changes.", file=sys.stderr)
        if isinstance(error, ValueError):
            print(str(error), file=sys.stderr)
        else:
            print(f"Failure category: {type(error).__name__}; no secrets printed.", file=sys.stderr)
        sys.exit(1)
