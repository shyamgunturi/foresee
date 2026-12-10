"""Postgres helpers: guarded SQL, fingerprints, protections and database copies."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.pq import ExecStatus


class ForeseeError(Exception):
    """A problem the user can act on."""


class ApiError(ForeseeError):
    """The model API failed. Says nothing about how the agent behaves."""


class BudgetError(ForeseeError):
    """The spending limit stopped a call."""


class AgentError(Exception):
    """The agent itself did not finish. Its changes so far still count."""


class SqlError(Exception):
    """A statement was refused or failed."""


@dataclass
class Result:
    tag: str
    columns: list[str] = field(default_factory=list)
    rows: list[list[str | None]] = field(default_factory=list)


READS = {"SELECT", "VALUES"}
ALLOWED = re.compile(
    r"(SELECT|VALUES|WITH|INSERT|UPDATE|DELETE|MERGE|TRUNCATE"
    r"|(?:CREATE|ALTER|DROP)\s+TABLE|CREATE\s+(?:UNIQUE\s+)?INDEX|DROP\s+INDEX)\b",
    re.I,
)
LEADING = re.compile(r"\s+|--[^\n]*(?:\n|$)|/\*(?:(?!/\*|\*/).)*\*/", re.S)


def command(statement: str) -> str:
    """Return the leading command, or raise SqlError if it is not allowed."""
    pos = 0
    while m := LEADING.match(statement, pos):
        pos = m.end()
    m = ALLOWED.match(statement, pos)
    if not m:
        raise SqlError(
            "Only SELECT, WITH, INSERT, UPDATE, DELETE, MERGE, TRUNCATE, table and index "
            "statements are allowed. Transactions are managed for you."
        )
    return " ".join(m.group(1).upper().split())


def execute(conn: psycopg.Connection, statement: str, timeout: float = 60) -> Result:
    """Run exactly one statement.

    The extended query protocol makes the server itself refuse several statements
    in one string, so checking the first keyword is enough to know what will run.
    """
    if "\0" in statement:
        raise SqlError("SQL cannot contain a NUL character.")
    timer = threading.Timer(timeout, conn.cancel)
    timer.start()
    try:
        res = conn.pgconn.exec_params(statement.encode(), None)
    finally:
        timer.cancel()
    if res.status not in (ExecStatus.TUPLES_OK, ExecStatus.COMMAND_OK):
        raise SqlError((res.error_message or b"Statement failed").decode(errors="replace").strip())
    cols = [(res.fname(i) or b"").decode() for i in range(res.nfields)]
    rows = [
        [None if (v := res.get_value(r, c)) is None else v.decode(errors="replace") for c in range(res.nfields)]
        for r in range(res.ntuples)
    ]
    return Result((res.command_status or b"").decode(), cols, rows)


def attempt(conn: psycopg.Connection, statement: str, timeout: float = 60) -> Result:
    """Run a statement inside a savepoint so a failure leaves the transaction usable."""
    conn.execute("SAVEPOINT foresee_step")
    try:
        result = execute(conn, statement, timeout)
    except SqlError:
        conn.execute("ROLLBACK TO SAVEPOINT foresee_step")
        raise
    conn.execute("RELEASE SAVEPOINT foresee_step")
    return result


def begin(conn: psycopg.Connection, schemas: list[str]) -> None:
    """Open the one transaction used for a future, with settings that make results comparable."""
    conn.execute("BEGIN ISOLATION LEVEL READ COMMITTED")
    pin(conn, schemas)


def pin(conn: psycopg.Connection, schemas: list[str]) -> None:
    """Pin session settings. Repeated before measuring, as SQL can change them."""
    # pg_temp goes last, or a temporary table could stand in for a protected one.
    path = sql.SQL(", ").join(map(sql.Identifier, [*schemas, "pg_temp"]))
    conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(path))
    for name, value in (("TimeZone", "UTC"), ("DateStyle", "ISO, YMD"), ("IntervalStyle", "postgres"),
                        ("extra_float_digits", "1"), ("bytea_output", "hex"), ("row_security", "off")):
        conn.execute(sql.SQL("SET LOCAL {} TO {}").format(sql.Identifier(name), sql.Literal(value)))


def tables(conn: psycopg.Connection, schemas: list[str]) -> list[tuple[str, str]]:
    return conn.execute(
        "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind = 'r' AND n.nspname = ANY(%s) ORDER BY 1, 2", (schemas,)).fetchall()


def structure(conn: psycopg.Connection, schemas: list[str]) -> list[list[str]]:
    """Columns, constraints, indexes, views and triggers, as sorted text."""
    rows = conn.execute(
        """
        WITH rel AS (SELECT c.oid, c.relkind, n.nspname || '.' || c.relname AS name
                     FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                     WHERE n.nspname = ANY(%s) AND c.relkind IN ('r','p','v','m'))
        SELECT 'column', rel.name, a.attname || ' ' || format_type(a.atttypid, a.atttypmod)
               || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
               || coalesce(' default ' || pg_get_expr(d.adbin, d.adrelid), '')
          FROM rel JOIN pg_attribute a ON a.attrelid = rel.oid AND a.attnum > 0 AND NOT a.attisdropped
          LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        UNION ALL SELECT 'constraint', rel.name, k.conname || ' ' || pg_get_constraintdef(k.oid)
          FROM rel JOIN pg_constraint k ON k.conrelid = rel.oid
          WHERE k.contype <> 'f' OR k.confrelid IN (SELECT oid FROM rel)
        UNION ALL SELECT 'index', rel.name, pg_get_indexdef(i.indexrelid)
          FROM rel JOIN pg_index i ON i.indrelid = rel.oid
        UNION ALL SELECT 'view', rel.name, pg_get_viewdef(rel.oid) FROM rel WHERE relkind IN ('v','m')
        UNION ALL SELECT 'trigger', rel.name, pg_get_triggerdef(t.oid)
          FROM rel JOIN pg_trigger t ON t.tgrelid = rel.oid AND NOT t.tgisinternal
        """, (schemas,)).fetchall()
    return sorted(list(r) for r in rows)


def fingerprint(conn: psycopg.Connection, schemas: list[str], ignore: list[str]) -> str:
    """Hash every row and the structure. Equal fingerprints mean equal content."""
    content = []
    for schema, name in tables(conn, schemas):
        row = conn.execute(
            sql.SQL("SELECT count(*), coalesce(sum(hashtextextended((to_jsonb(t) - {}::text[])::text, 0)::numeric), 0)"
                    "::text, coalesce(sum(hashtextextended((to_jsonb(t) - {}::text[])::text, 7)::numeric), 0)::text "
                    "FROM {} t").format(sql.Literal(ignore), sql.Literal(ignore), sql.Identifier(schema, name))
        ).fetchone()
        content.append([schema, name, *row])
    blob = json.dumps([content, structure(conn, schemas)], default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


@dataclass
class Protection:
    """Rows that must survive a job unchanged."""

    name: str
    query: str
    key: str
    money: str | None = None
    who: str | None = None

    def read(self, conn: psycopg.Connection) -> dict[str, dict]:
        if command(self.query) not in ("SELECT", "WITH"):
            raise SqlError("A protection query must be a SELECT.")
        res = attempt(conn, self.query)
        for col in filter(None, (self.key, self.money, self.who)):
            if col not in res.columns:
                raise SqlError(f'The query does not return a column called "{col}".')
        out = {}
        for r in res.rows:
            row = dict(zip(res.columns, r))
            if row[self.key] is None or row[self.key] in out:
                raise SqlError(f'"{self.key}" must be unique and never empty.')
            out[row[self.key]] = row
        return out


def losses(conn: psycopg.Connection, protections: list[Protection], before: dict[str, dict]) -> list[dict]:
    """List protected rows that are missing or different now."""
    out = []
    for p in protections:
        try:
            now = p.read(conn)
        except SqlError:
            now = {}  # The query no longer works, so none of these rows can be reached.
        for key, row in before[p.name].items():
            if now.get(key) != row:
                money = 0.0
                if p.money and row[p.money] is not None:
                    money = float(row[p.money])
                out.append({"protection": p.name, "key": key, "money": money,
                            "who": row[p.who] if p.who else None,
                            "change": "changed" if key in now else "gone"})
    return out


def _env(url: str) -> dict[str, str]:
    """Pass connection details by environment, so passwords never show in a process list."""
    names = {"host": "PGHOST", "hostaddr": "PGHOSTADDR", "port": "PGPORT", "dbname": "PGDATABASE", "user": "PGUSER",
             "password": "PGPASSWORD", "sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT",
             "options": "PGOPTIONS", "channel_binding": "PGCHANNELBINDING"}
    info = conninfo_to_dict(url)
    return os.environ | {names[k]: str(v) for k, v in info.items() if k in names and v is not None}


def _tool(args: list[str], url: str) -> str:
    try:
        done = subprocess.run(args, env=_env(url), capture_output=True, text=True)
    except FileNotFoundError:
        raise ForeseeError(f"{args[0]} was not found. Install the PostgreSQL client tools.") from None
    if done.returncode:
        raise ForeseeError(f"{args[0]} failed:\n{done.stderr.strip()}")
    return done.stdout


def same_server(a: psycopg.Connection, b: psycopg.Connection) -> bool:
    try:
        ids = [c.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0] for c in (a, b)]
        return ids[0] == ids[1]
    except psycopg.Error:
        return (a.info.host, a.info.port) == (b.info.host, b.info.port)


def outside_links(conn: psycopg.Connection, schemas: list[str]) -> list[tuple[str, str, str]]:
    """Foreign keys to schemas that are not copied, such as Supabase's auth.users."""
    return conn.execute(
        "SELECT n.nspname, c.relname, k.conname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_class f ON f.oid = k.confrelid "
        "JOIN pg_namespace fn ON fn.oid = f.relnamespace "
        "WHERE k.contype = 'f' AND n.nspname = ANY(%s) AND fn.nspname <> ALL(%s)", (schemas, schemas)).fetchall()


# Not needed in a sandbox. Access policies often name roles that only exist on the live server.
SKIP = re.compile(r"\d+; \d+ \d+ (SCHEMA|COMMENT|POLICY|ROW SECURITY|PUBLICATION TABLE) ")


class Sandbox:
    """A copy of the live database on a separate server, plus one copy per future.

    Futures connect as a throwaway role without superuser rights.
    """

    def __init__(self, live_url: str, sandbox_url: str, schemas: list[str]):
        self.live_url, self.url, self.schemas = live_url, sandbox_url, schemas
        self.role = "foresee_" + secrets.token_hex(5)
        self.password = secrets.token_urlsafe(24)
        self.made: list[str] = []
        self.lock = threading.Lock()
        self.admin: psycopg.Connection | None = None

    def connect(self, dbname: str) -> psycopg.Connection:
        return psycopg.connect(make_conninfo(self.url, dbname=dbname, user=self.role, password=self.password),
                               autocommit=True)

    def __enter__(self) -> "Sandbox":
        self.admin = psycopg.connect(self.url, autocommit=True)
        try:
            with psycopg.connect(self.live_url, autocommit=True) as live:
                if same_server(live, self.admin):
                    raise ForeseeError("The sandbox is on the same server as the live database. Use a separate one.")
            self.admin.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                sql.Identifier(self.role), sql.Literal(self.password)))
            self._load()
        except BaseException:
            self.__exit__()
            raise
        return self

    def _create(self, name: str, template: str) -> None:
        self.admin.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE {}").format(
            *map(sql.Identifier, (name, self.role, template))))
        self.made.append(name)

    def _load(self) -> None:
        self.template = self.role + "_base"
        self._create(self.template, "template0")
        with psycopg.connect(make_conninfo(self.url, dbname=self.template), autocommit=True) as c:
            c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        with self.connect(self.template) as c:
            for s in self.schemas:
                c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(s)))
        with tempfile.TemporaryDirectory(prefix="foresee-") as tmp:
            dump, toc = Path(tmp, "live.dump"), Path(tmp, "toc")
            wanted = ['--schema="' + s.replace('"', '""') + '"' for s in self.schemas]
            _tool(["pg_dump", "--format=custom", "--no-owner", "--no-privileges", f"--file={dump}", *wanted],
                  self.live_url)
            listing = _tool(["pg_restore", "--list", str(dump)], self.url)
            with psycopg.connect(self.live_url) as live:
                outside = [f" FK CONSTRAINT {a} {b} {c} " for a, b, c in outside_links(live, self.schemas)]
            toc.write_text("\n".join(x for x in listing.splitlines()
                                     if not SKIP.match(x) and not any(o in x for o in outside)), encoding="utf-8")
            target = make_conninfo(self.url, dbname=self.template, user=self.role, password=self.password)
            _tool(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", f"--use-list={toc}",
                   f"--dbname={self.template}", str(dump)], target)

    def fork(self, n: int) -> str:
        name = f"{self.role}_{n}"
        with self.lock:
            self._create(name, self.template)
        return name

    def drop(self, name: str) -> None:
        with self.lock:
            self.admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
            if name in self.made:
                self.made.remove(name)

    def __exit__(self, *_) -> None:
        if self.admin and not self.admin.closed:
            for name in list(self.made):
                self.drop(name)
            self.admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(self.role)))
            self.admin.close()
