"""Command line: init, rehearse, apply."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from pathlib import Path

import psycopg
from psycopg import sql

from . import __version__, db, engine, report
from .agent import agent_drivers
from .db import ForeseeError

RUNS = Path(".foresee/runs")


def env(name: str) -> str:
    if not (value := os.environ.get(name)):
        raise ForeseeError(f"Set {name} first. See the README.")
    return value


def init(args) -> None:
    path = Path(args.config)
    if path.exists():
        raise ForeseeError(f"{path} already exists.")
    with psycopg.connect(env("FORESEE_LIVE_URL")) as conn:
        conn.read_only = True
        found = conn.execute(
            "SELECT n.nspname, c.relname, a.attname FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = i.indkey[0] "
            "WHERE i.indisprimary AND i.indnkeyatts = 1 AND c.relkind = 'r' AND n.nspname = 'public' ORDER BY 2").fetchall()
        blocks = [f"[[protect]]\nname = {json.dumps(t)}\nkey = {json.dumps(k)}\n"
                  f"query = {json.dumps(sql.SQL('SELECT * FROM {}').format(sql.Identifier(s, t)).as_string(conn))}\n"
                  for s, t, k in found]
    path.write_text(
        "# Rows returned by each query must survive a job unchanged.\n"
        "# This starts strict: every table with a simple primary key is fully protected.\n"
        "# Narrow or remove the tables your job is meant to change.\n\n"
        'schemas = ["public"]\n\n# Columns that differ on every run, such as updated_at.\nignore_columns = []\n\n'
        + "\n".join(blocks), encoding="utf-8")
    print(f"Wrote {path} with {len(found)} protected tables. Edit it before you rehearse.")


def rehearse(args) -> None:
    cfg = engine.Config.load(Path(args.config))
    job, goal = args.job, args.goal
    if args.plans:
        try:
            raw = tomllib.loads(Path(args.plans).read_text(encoding="utf-8"))
            drivers = [(p["label"], engine.plan_driver(p["sql"])) for p in raw["plan"]]
        except (OSError, KeyError, tomllib.TOMLDecodeError) as e:
            raise ForeseeError(f"{args.plans} could not be read: {e}") from None
        job, goal = job or raw.get("job", ""), goal or raw.get("goal")
    else:
        if not job:
            raise ForeseeError('Say what the job is, for example: foresee rehearse "Delete the test accounts"')
        drivers = agent_drivers(job, args.futures, env("FORESEE_BASE_URL"), env("FORESEE_API_KEY"), env("FORESEE_MODEL"))
        print("Note: the agent's query results are sent to your model provider.")
    print(f"Copying the live database, then rehearsing {len(drivers)} futures.")
    run = engine.rehearse(cfg, env("FORESEE_LIVE_URL"), env("FORESEE_SANDBOX_URL"), job, drivers, goal,
                          notify=lambda f: print(f"  Future {f.number} finished"))
    folder = engine.save(run, RUNS)
    (folder / "report.html").write_text(report.render(run), encoding="utf-8")
    futures = [engine.load_future(f) for f in run["futures"]]
    print()
    for f in futures:
        print(f"  {f.number:>2}  {report.headline(f):<28} {f.label}")
        if f.error:
            print(f"      {f.error.splitlines()[0]}")
    print(f"\nReport: {folder / 'report.html'}")
    if pick := engine.best(futures):
        print(f"To run future {pick.number} for real: foresee apply {run['id']} {pick.number}")
    else:
        print("No future was safe, so none can be applied.")
        sys.exit(2)


def apply(args) -> None:
    path = RUNS / args.run / "run.json"
    if not path.is_file():
        raise ForeseeError(f"There is no run called {args.run} here.")
    run, live = json.loads(path.read_text(encoding="utf-8")), env("FORESEE_LIVE_URL")
    fut = next((engine.load_future(f) for f in run["futures"] if f["number"] == args.future), None)
    if fut and fut.verdict == "safe":
        info = psycopg.conninfo.conninfo_to_dict(live)
        name = info.get("dbname") or info.get("user") or ""
        print(f"This will change the live database {name} on {info.get('host', 'this computer')}:\n")
        print("\n".join(f"  {s.sql}" for s in fut.writes))
        if input(f"\nType the database name ({name}) to continue: ").strip() != name:
            raise ForeseeError("The name did not match. Nothing was applied.")
    engine.apply(run, args.future, live)
    engine.save(run, RUNS)
    print(f"Future {args.future} is applied. The live result matches the rehearsal.")


def main() -> None:
    p = argparse.ArgumentParser(prog="foresee", description="Rehearse an AI agent's database job before it runs for real.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(required=True)
    c = sub.add_parser("init", help="write a starter config from the live database")
    c.set_defaults(go=init)
    r = sub.add_parser("rehearse", help="try a job on copies of the live database")
    r.add_argument("job", nargs="?", help="the job, in plain words")
    r.add_argument("-n", "--futures", type=int, default=5, choices=range(1, 21), metavar="1-20")
    r.add_argument("--goal", help="a query that returns 0 once the job is done")
    r.add_argument("--plans", help="rehearse written SQL plans from a TOML file instead of an AI agent")
    r.set_defaults(go=rehearse)
    a = sub.add_parser("apply", help="run one safe future on the live database")
    a.add_argument("run")
    a.add_argument("future", type=int)
    a.set_defaults(go=apply)
    for s in (c, r):
        s.add_argument("--config", default="foresee.toml")
    args = p.parse_args()
    try:
        args.go(args)
    except (ForeseeError, psycopg.Error) as e:
        sys.exit(f"Error: {e}")
