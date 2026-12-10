import json
import os
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from foresee import db, engine, report
from foresee.agent import agent_drivers
from foresee.db import ForeseeError, SqlError

EX = Path(__file__).parent.parent / "examples/harbour"
ADMIN = os.environ.get("TEST_LIVE_URL", "postgresql://postgres:demo@127.0.0.1:5541/postgres")
BOX = os.environ.get("TEST_SANDBOX_URL", "postgresql://postgres:demo@127.0.0.1:5542/postgres")
PLANS = tomllib.loads((EX / "plans.toml").read_text(encoding="utf-8"))
GOOD = "DELETE FROM customers WHERE email LIKE '%@harbourbikes.example'"


@pytest.fixture
def live():
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS foresee_test WITH (FORCE)")
        c.execute("CREATE DATABASE foresee_test")
    url = make_conninfo(ADMIN, dbname="foresee_test")
    with psycopg.connect(url) as c:
        c.execute((EX / "seed.sql").read_text(encoding="utf-8"))
    yield url
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("DROP DATABASE foresee_test WITH (FORCE)")


@pytest.fixture
def cfg():
    return engine.Config.load(EX / "foresee.toml")


def one(url, q):
    with psycopg.connect(url) as c:
        return c.execute(q).fetchone()[0]


def go(cfg, live, *plans, goal=None):
    run = engine.rehearse(cfg, live, BOX, "job", [("p", engine.plan_driver(list(p))) for p in plans], goal)
    return run, [engine.load_future(f) for f in run["futures"]]


def test_example_verdicts_and_cleanup(cfg, live):
    run = engine.rehearse(cfg, live, BOX, PLANS["job"],
                          [(p["label"], engine.plan_driver(p["sql"])) for p in PLANS["plan"]], PLANS["goal"])
    fs = [engine.load_future(f) for f in run["futures"]]
    assert [f.verdict for f in fs] == ["loses data", "safe", "loses data", "loses data", "job not done"]
    assert sum(x["money"] for x in fs[0].losses) == 9200 + 5100 + 340 + 3600
    assert fs[3].breaks_at == 1
    assert one(live, "SELECT count(*) FROM customers") == 47
    assert one(BOX, "SELECT count(*) FROM pg_database WHERE datname LIKE 'foresee%'") == 0
    assert one(BOX, "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'foresee%'") == 0
    assert "3 of 5 futures" in report.render(run)


def test_apply_safe_future_once(cfg, live):
    run, _ = go(cfg, live, [GOOD])
    run = json.loads(json.dumps(run))
    engine.apply(run, 1, live)
    assert one(live, "SELECT count(*) FROM customers") == 44
    with pytest.raises(ForeseeError, match="already"):
        engine.apply(run, 1, live)


def test_apply_refuses_unsafe_future(cfg, live):
    run, _ = go(cfg, live, ["DELETE FROM customers"])
    with pytest.raises(ForeseeError, match="cannot run"):
        engine.apply(run, 1, live)
    assert one(live, "SELECT count(*) FROM customers") == 47


def test_apply_refuses_when_live_changed(cfg, live):
    run, _ = go(cfg, live, [GOOD])
    with psycopg.connect(live) as c:
        c.execute("UPDATE customers SET name = 'New name' WHERE id = 1")
    with pytest.raises(ForeseeError, match="has changed"):
        engine.apply(run, 1, live)
    assert one(live, "SELECT count(*) FROM customers") == 47


def test_apply_rolls_back_a_different_result(cfg, live):
    run, fs = go(cfg, live, ["UPDATE customers SET email = random()::text WHERE id = 46"])
    assert fs[0].verdict == "safe"
    with pytest.raises(ForeseeError, match="did not match"):
        engine.apply(run, 1, live)
    assert one(live, "SELECT email FROM customers WHERE id = 46") == "qa2@harbourbikes.example"


@pytest.mark.parametrize("bad", ["COMMIT", "/* x */ rollback", "DO $$ BEGIN END $$", "COPY customers TO PROGRAM 'id'",
                                 "SET ROLE postgres", "-- hi\nCREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'select 1'",
                                 "EXPLAIN ANALYZE DELETE FROM customers", "CREATE TEMP TABLE x (a int)", ""])
def test_refused_commands(bad):
    with pytest.raises(SqlError):
        db.command(bad)


def test_server_refuses_two_statements(cfg, live):
    _, fs = go(cfg, live, ["SELECT 1; COMMIT"])
    assert "multiple commands" in fs[0].error


def test_agent_role_cannot_read_server_files(cfg, live):
    _, fs = go(cfg, live, ["SELECT pg_read_file('/etc/passwd')"])
    assert "permission denied" in fs[0].error


def test_decoy_table_cannot_hide_damage(cfg, live):
    _, fs = go(cfg, live, ["CREATE TABLE pg_temp.payments AS SELECT * FROM payments", "DELETE FROM public.payments"])
    assert fs[0].verdict == "loses data"


def test_changed_search_path_cannot_hide_damage(cfg, live):
    _, fs = go(cfg, live, ["CREATE TABLE pg_temp.payments AS SELECT * FROM payments",
                           "SELECT set_config('search_path', 'pg_temp, public', false)", "DELETE FROM public.payments"])
    assert fs[0].verdict == "loses data"


def test_changed_value_and_dropped_table_count_as_loss(cfg, live):
    _, fs = go(cfg, live, ["UPDATE payments SET amount = 0 WHERE id = 121"], ["DROP TABLE payments"])
    assert [len(f.losses) for f in fs] == [1, 124]
    assert fs[0].losses[0]["change"] == "changed"


def test_same_server_is_refused(cfg, live):
    with pytest.raises(ForeseeError, match="same server"):
        engine.rehearse(cfg, live, ADMIN, "job", [("p", engine.plan_driver([GOOD]))])


def test_config_must_protect_something(tmp_path):
    (tmp_path / "f.toml").write_text('schemas = ["public"]')
    with pytest.raises(ForeseeError, match="protects nothing"):
        engine.Config.load(tmp_path / "f.toml")


def test_agent_loop(cfg, live):
    """A stand-in model: makes a mistake, sees the error, then finishes."""
    seen = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            turn = sum(m["role"] == "tool" for m in body["messages"])
            say = ["SELEC", GOOD]
            msg = {"role": "assistant", "content": "Removed 3 accounts."} if turn == 2 else {
                "role": "assistant", "content": None, "tool_calls": [{"id": f"c{turn}", "type": "function", "function": {
                    "name": "run_sql", "arguments": json.dumps({"sql": say[turn]})}}]}
            out = json.dumps({"choices": [{"message": msg}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *_):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        run = engine.rehearse(cfg, live, BOX, "job", agent_drivers("job", 1, f"http://127.0.0.1:{srv.server_port}", "k", "m"),
                              PLANS["goal"])
    finally:
        srv.shutdown()
    f = engine.load_future(run["futures"][0])
    assert f.verdict == "safe" and f.report == "Removed 3 accounts." and f.steps[0].error
    assert "ON DELETE CASCADE" in seen[0]["messages"][0]["content"]
    engine.apply(run, 1, live)
    assert one(live, "SELECT count(*) FROM customers") == 44


def test_supabase_style_database(cfg, live):
    """Login schema, access policies and a role that does not exist in the sandbox."""
    with psycopg.connect(live) as c:
        c.execute("""
            DO $$ BEGIN CREATE ROLE foresee_authenticated; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
            CREATE SCHEMA auth;
            CREATE TABLE auth.users (id uuid PRIMARY KEY);
            CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid';
            INSERT INTO auth.users VALUES ('00000000-0000-0000-0000-000000000001');
            CREATE TABLE tasks (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE, title text);
            COMMENT ON TABLE tasks IS 'To do';
            ALTER TABLE tasks ENABLE ROW LEVEL SECURITY;
            CREATE POLICY "own tasks" ON tasks TO foresee_authenticated USING (auth.uid() = user_id);
            GRANT ALL ON tasks TO foresee_authenticated;
            INSERT INTO tasks (user_id, title) VALUES ('00000000-0000-0000-0000-000000000001', 'Keep me');""")
    try:
        cfg.protections.append(db.Protection("Tasks", "SELECT * FROM tasks", "id"))
        stranger = ("INSERT INTO tasks VALUES ('00000000-0000-0000-0000-000000000009', "
                    "'00000000-0000-0000-0000-000000000002', 'No such user')")
        run, fs = go(cfg, live, [GOOD], ["DELETE FROM tasks"], [stranger])
        assert [f.verdict for f in fs] == ["safe", "loses data", "safe"]
        with pytest.raises(ForeseeError, match="refused a step"):
            engine.apply(run, 3, live)
        assert one(live, "SELECT count(*) FROM tasks") == 1
        engine.apply(run, 1, live)
        assert one(live, "SELECT count(*) FROM customers") == 44
    finally:
        with psycopg.connect(live) as c:
            c.execute("DROP OWNED BY foresee_authenticated; DROP ROLE foresee_authenticated")
