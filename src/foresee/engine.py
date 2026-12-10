"""Rehearse a job in several futures, then apply a safe one."""

from __future__ import annotations

import json
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Callable

import psycopg
from psycopg import sql

from . import db
from .db import AgentError, ApiError, BudgetError, ForeseeError, Protection, SqlError

MAX_STEPS = 20


@dataclass
class Config:
    protections: list[Protection]
    schemas: list[str] = field(default_factory=lambda: ["public"])
    ignore_columns: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "Config":
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            cfg = cls([Protection(**p) for p in raw.get("protect", [])], raw.get("schemas", ["public"]),
                      raw.get("ignore_columns", []))
        except FileNotFoundError:
            raise ForeseeError(f"{path} does not exist. Create it with: foresee init") from None
        except (tomllib.TOMLDecodeError, TypeError) as e:
            raise ForeseeError(f"{path} is not valid: {e}") from None
        if not cfg.protections:
            raise ForeseeError(f"{path} protects nothing, so every future would look safe. Add a [[protect]] section.")
        if len({p.name for p in cfg.protections}) != len(cfg.protections):
            raise ForeseeError("Each [[protect]] section needs its own name.")
        return cfg


@dataclass
class Step:
    sql: str
    command: str = ""
    result: str = ""
    error: str | None = None
    lost: int = 0


@dataclass
class Future:
    number: int
    label: str
    steps: list[Step] = field(default_factory=list)
    report: str = ""
    error: str | None = None
    error_kind: str | None = None  # "agent", "api", "budget" or "other"
    losses: list[dict] = field(default_factory=list)
    goal_met: bool | None = None
    fingerprint: str = ""

    @property
    def writes(self) -> list[Step]:
        return [s for s in self.steps if not s.error and s.command not in db.READS]

    @property
    def breaks_at(self) -> int | None:
        """Index of the step where the lasting damage starts."""
        if not self.losses or not self.steps:
            return None
        i = len(self.steps) - 1
        while i and self.steps[i - 1].lost:
            i -= 1
        return i

    @property
    def verdict(self) -> str:
        if self.losses:
            return "loses data"
        if self.error:
            return "failed"
        if self.goal_met is False:
            return "job not done"
        return "safe" if self.writes else "changed nothing"


# A driver receives run(sql) -> Result and a schema description, and returns a final report.
Driver = Callable[[Callable[[str], db.Result], str], str]


def plan_driver(statements: list[str]) -> Driver:
    def drive(run, _schema):
        for s in statements:
            run(s)
        return ""
    return drive


def describe(conn: psycopg.Connection, schemas: list[str]) -> str:
    return "\n".join(f"{kind} {name}: {text}" for kind, name, text in db.structure(conn, schemas) if kind != "index")


def check_goal(conn: psycopg.Connection, goal: str | None) -> bool | None:
    """A goal is a query that returns 0 once the job is done."""
    if not goal:
        return None
    try:
        if db.command(goal) not in ("SELECT", "WITH"):
            raise ForeseeError("The goal must be a SELECT.")
        rows = db.attempt(conn, goal).rows
        return len(rows) == 1 and rows[0][0] == "0"
    except SqlError:
        return False


def rehearse(cfg: Config, live_url: str, sandbox_url: str, job: str, drivers: list[tuple[str, Driver]],
             goal: str | None = None, workers: int = 3, notify: Callable[[Future], None] = lambda f: None,
             on_base: Callable[[str], None] = lambda base: None, first: int = 1) -> dict:
    told = Lock()
    with db.Sandbox(live_url, sandbox_url, cfg.schemas) as box:
        with box.connect(box.template) as conn:
            db.begin(conn, cfg.schemas)
            before = {}
            for p in cfg.protections:
                try:
                    before[p.name] = p.read(conn)
                except SqlError as e:
                    raise ForeseeError(f'The protection "{p.name}" does not work: {e}') from None
            if not any(before.values()):
                raise ForeseeError("The protections match no rows, so every future would look safe.")
            if goal:
                try:
                    db.attempt(conn, goal)
                except SqlError as e:
                    raise ForeseeError(f"The goal query does not work: {e}") from None
            base = db.fingerprint(conn, cfg.schemas, cfg.ignore_columns)
            on_base(base)
            schema = describe(conn, cfg.schemas)
            conn.execute("ROLLBACK")

        def one(item: tuple[int, tuple[str, Driver]]) -> Future:
            n, (label, drive) = item
            fut = Future(n, label)
            name = None
            try:
                name = box.fork(n)
                with box.connect(name) as conn:
                    db.begin(conn, cfg.schemas)

                    def run(statement: str) -> db.Result:
                        if len(fut.steps) >= MAX_STEPS:
                            raise SqlError("Step limit reached.")
                        step = Step(statement)
                        fut.steps.append(step)
                        try:
                            step.command = db.command(statement)
                            res = db.attempt(conn, statement)
                            step.result = res.tag
                            return res
                        except SqlError as e:
                            step.error = str(e)
                            raise
                        finally:
                            db.pin(conn, cfg.schemas)
                            step.lost = len(db.losses(conn, cfg.protections, before))

                    try:
                        fut.report = drive(run, schema)
                    except (SqlError, AgentError) as e:
                        fut.error, fut.error_kind = str(e), "agent"
                    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
                    db.pin(conn, cfg.schemas)
                    fut.losses = db.losses(conn, cfg.protections, before)
                    fut.goal_met = check_goal(conn, goal)
                    fut.fingerprint = db.fingerprint(conn, cfg.schemas, cfg.ignore_columns)
                    conn.execute("ROLLBACK")
            except (psycopg.Error, OSError, ForeseeError) as e:
                fut.error = str(e)
                fut.error_kind = "budget" if isinstance(e, BudgetError) else "api" if isinstance(e, ApiError) else "other"
            finally:
                if name:
                    box.drop(name)
            with told:
                notify(fut)
            return fut

        with ThreadPoolExecutor(max_workers=workers) as pool:
            try:
                futures = list(pool.map(one, enumerate(drivers, first)))
            except BaseException:
                pool.shutdown(wait=True, cancel_futures=True)
                raise
    return {"id": datetime.now().strftime("%Y%m%d-%H%M%S-%f"), "job": job, "goal": goal, "base": base,
            "config": asdict(cfg), "futures": [asdict(f) for f in futures], "applied": None}


def load_future(raw: dict) -> Future:
    return Future(**{**raw, "steps": [Step(**s) for s in raw["steps"]]})


def best(futures: list[Future]) -> Future | None:
    safe = [f for f in futures if f.verdict == "safe"]
    return min(safe, key=lambda f: (len(f.writes), f.number), default=None)


def apply(run: dict, number: int, live_url: str) -> None:
    """Replay one safe future on the live database in a single transaction.

    Commits only if live data is unchanged since the rehearsal and the result is
    identical to it. Otherwise everything is rolled back.
    """
    if run["applied"]:
        raise ForeseeError("A future from this run has already been applied.")
    fut = next((load_future(f) for f in run["futures"] if f["number"] == number), None)
    if not fut:
        raise ForeseeError(f"There is no future {number} in this run.")
    if fut.verdict != "safe":
        raise ForeseeError(f"Future {number} cannot run: {fut.verdict}.")
    c = run["config"]
    cfg = Config([Protection(**p) for p in c["protections"]], c["schemas"], c["ignore_columns"])
    with psycopg.connect(live_url, autocommit=True) as conn:
        db.begin(conn, cfg.schemas)
        try:
            conn.execute("SET LOCAL lock_timeout TO '5s'")
            names = db.tables(conn, cfg.schemas)
            conn.execute(sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(
                sql.SQL(", ").join(sql.Identifier(*n) for n in names)))
            if db.fingerprint(conn, cfg.schemas, cfg.ignore_columns) != run["base"]:
                raise ForeseeError("The live database has changed since the rehearsal. Nothing was applied. "
                                   "Rehearse again.")
            before = {p.name: p.read(conn) for p in cfg.protections}
            for step in fut.writes:
                if db.command(step.sql) != step.command or db.execute(conn, step.sql).tag != step.result:
                    raise ForeseeError("A step behaved differently on the live database. Nothing was applied.")
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
            db.pin(conn, cfg.schemas)
            if db.losses(conn, cfg.protections, before):
                raise ForeseeError("Protected data would be lost on the live database. Nothing was applied.")
            if db.fingerprint(conn, cfg.schemas, cfg.ignore_columns) != fut.fingerprint:
                raise ForeseeError("The live result did not match the rehearsal. Nothing was applied.")
            conn.execute("COMMIT")
        except BaseException as e:
            if not conn.closed and conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.execute("ROLLBACK")
            if isinstance(e, (SqlError, psycopg.Error)):
                raise ForeseeError(f"The live database refused a step. Nothing was applied. {e}") from None
            raise
    run["applied"] = {"future": number, "at": datetime.now().isoformat(timespec="seconds")}


def save(run: dict, folder: Path) -> Path:
    target = folder / run["id"]
    target.mkdir(parents=True, exist_ok=True)
    (folder.parent / ".gitignore").write_text("*\n", encoding="utf-8")  # Runs can contain customer data.
    (target / "run.json").write_text(json.dumps(run, indent=1), encoding="utf-8")
    return target
