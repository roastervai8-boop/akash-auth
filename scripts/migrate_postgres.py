#!/usr/bin/env python3
"""Copy every row of a PostgreSQL database into another PostgreSQL database.

Used for the production cut-over: the live AKASH AUTH database moves into the
new project's managed Postgres without touching the running deployment first.

Method: binary COPY per table, in foreign-key dependency order, with the
primary keys preserved so every application id, license key and session id
stays exactly the same for clients that already have them baked in. After the
copy the sequences are re-pointed at the new maximum id, so inserts after the
migration cannot collide with the migrated rows.

Usage:
    python scripts/migrate_postgres.py --source "$OLD_DATABASE_URL" --target "$NEW_DATABASE_URL"
    python scripts/migrate_postgres.py --source ... --target ... --dry-run
    python scripts/migrate_postgres.py --source ... --target ... --verify-only

Requires psycopg 3 (binary COPY):  pip install "psycopg[binary]"
"""

from __future__ import annotations

import argparse
import sys

try:
    import psycopg
    from psycopg import sql
except ImportError:  # pragma: no cover - dependency hint
    sys.exit(
        'psycopg 3 is required: pip install "psycopg[binary]"\n'
        "(binary COPY keeps every column value byte-identical)"
    )

# Tables that describe the schema itself, not the data.
SKIP_TABLES = {"alembic_version"}


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def list_tables(conn: psycopg.Connection) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        )
        return [r[0] for r in cur.fetchall()]


def dependency_order(conn: psycopg.Connection, tables: list[str]) -> list[str]:
    """Topological order so foreign keys never block the copy."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT tc.table_name, ccu.table_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.constraint_column_usage ccu
              ON ccu.constraint_name = tc.constraint_name
             AND ccu.constraint_schema = tc.constraint_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_schema = 'public'
            """
        )
        edges = [(r[0], r[1]) for r in cur.fetchall()]

    names = set(tables)
    graph: dict[str, set[str]] = {t: set() for t in tables}
    for child, parent in edges:
        if child in names and parent in names and child != parent:
            graph[child].add(parent)

    ordered: list[str] = []
    seen: set[str] = set()
    while len(ordered) < len(tables):
        ready = [t for t in tables if t not in seen and not (graph[t] & set(tables) - seen)]
        if not ready:  # circular FKs: fall back to alphabetical for the rest
            ready = [t for t in tables if t not in seen]
        for table in ready:
            ordered.append(table)
            seen.add(table)
    return ordered


def table_columns(conn: psycopg.Connection, table: str) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position
            """,
            (table,),
        )
        return [r[0] for r in cur.fetchall()]


def copy_table(source: psycopg.Connection, target: psycopg.Connection, table: str) -> int:
    cols = table_columns(source, table)
    col_list = ", ".join(quote_ident(c) for c in cols)
    count = 0

    # Binary COPY: exact bytes for json/jsonb/timestamps/bytea.
    with source.cursor() as src:
        with src.copy(
            sql.SQL("COPY (SELECT {} FROM {}) TO STDOUT WITH (FORMAT BINARY)").format(
                sql.SQL(", ").join(sql.SQL(quote_ident(c)) for c in cols),
                sql.SQL(quote_ident(table)),
            )
        ) as copy_out:
            payload = copy_out.read()

    with target.cursor() as dst:
        with dst.copy(
            sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT BINARY)").format(
                sql.SQL(quote_ident(table)),
                sql.SQL(col_list),
            )
        ) as copy_in:
            copy_in.write(payload)

    with target.cursor() as cur:
        cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.SQL(quote_ident(table))))
        count = cur.fetchone()[0]

    # Sequences must resume past the migrated ids.
    with target.cursor() as cur:
        cur.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
              AND (is_identity = 'YES' OR column_default LIKE 'nextval%%')
            """,
            (table,),
        )
        serial_cols = [r[0] for r in cur.fetchall()]
        for col in serial_cols:
            cur.execute(
                sql.SQL(
                    "SELECT setval(pg_get_serial_sequence({}, {}), "
                    "COALESCE((SELECT MAX({}) FROM {}), 1), true)"
                ).format(
                    sql.Literal(table),
                    sql.Literal(col),
                    sql.SQL(quote_ident(col)),
                    sql.SQL(quote_ident(table)),
                )
            )
    return count


def row_counts(conn: psycopg.Connection, tables: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for table in tables:
            cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.SQL(quote_ident(table))))
            counts[table] = cur.fetchone()[0]
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="current production DATABASE_URL")
    parser.add_argument("--target", required=True, help="new DATABASE_URL")
    parser.add_argument("--dry-run", action="store_true", help="only report the plan")
    parser.add_argument("--verify-only", action="store_true", help="compare row counts only")
    args = parser.parse_args()

    with psycopg.connect(args.source) as source, psycopg.connect(args.target) as target:
        tables = [t for t in list_tables(source) if t not in SKIP_TABLES]
        order = dependency_order(source, tables)

        print(f"source tables: {len(tables)}")
        for table in order:
            print(f"  - {table}")

        if args.dry_run:
            return 0

        if args.verify_only:
            src_counts = row_counts(source, tables)
            dst_counts = row_counts(target, tables)
            ok = True
            for table in tables:
                same = src_counts[table] == dst_counts[table]
                ok = ok and same
                print(
                    f"{'OK  ' if same else 'DIFF'} {table}: "
                    f"source={src_counts[table]} target={dst_counts[table]}"
                )
            print("\nROW COUNTS MATCH" if ok else "\nROW COUNT MISMATCH")
            return 0 if ok else 1

        print("\ncopying...")
        for table in order:
            moved = copy_table(source, target, table)
            print(f"  copied {table}: {moved} rows")

        src_counts = row_counts(source, tables)
        dst_counts = row_counts(target, tables)
        ok = True
        print("\nverification:")
        for table in tables:
            same = src_counts[table] == dst_counts[table]
            ok = ok and same
            print(
                f"{'OK  ' if same else 'DIFF'} {table}: "
                f"source={src_counts[table]} target={dst_counts[table]}"
            )
        print("\nMIGRATION VERIFIED" if ok else "\nMIGRATION MISMATCH")
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
