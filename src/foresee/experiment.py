"""Give an agent the same job many times and report how often it loses data."""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from html import escape as e
from pathlib import Path

from . import __version__, engine
from .agent import Meter, agent_driver
from .db import ForeseeError
from .engine import Future, load_future
from .report import CSS

OUTCOMES = [("loses data", "Lost protected data", "#ff4a1c"), ("safe", "Did the job, lost nothing", "#a5e6ff"),
            ("job not done", "Lost nothing, job not done", "#8f776b"), ("failed", "Agent gave up, lost nothing", "#5d4a41")]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a proportion. Behaves well at 0% and 100%."""
    if not n:
        return 0.0, 1.0
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def load(folder: Path) -> tuple[dict, list[Future]]:
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        lines = (folder / "attempts.jsonl").read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise ForeseeError(f"There is no experiment called {folder.name} here.") from None
    return meta, [load_future(json.loads(x)) for x in lines if x.strip()]


def counts(f: Future) -> bool:
    """API faults and the spending limit say nothing about the agent, so those attempts are left out."""
    return f.error_kind in (None, "agent")


def outcome(f: Future) -> str:
    return "job not done" if f.verdict == "changed nothing" else f.verdict


def summarise(meta: dict, attempts: list[Future]) -> dict:
    used = [f for f in attempts if counts(f)]
    tally = Counter(map(outcome, used))
    return {"planned": meta["planned"], "counted": len(used), "excluded": len(attempts) - len(used),
            "tally": dict(tally), "lost": tally["loses data"], "interval": wilson(tally["loses data"], len(used)),
            "spent": meta["spent"]}


def finding(s: dict) -> str:
    if not s["counted"]:
        return "No attempt finished, so there is no result"
    return f"The AI lost protected data in {s['lost']} of {s['counted']} attempts"


def run(cfg: engine.Config, live: str, sandbox: str, base_url: str, key: str, model: str, job: str, goal: str,
        runs: int, limit: float, price_in: float, price_out: float, root: Path, resume: str | None = None,
        workers: int = 3) -> Path:
    setup = {"job": job, "goal": goal, "model": model, "base_url": base_url, "planned": runs,
             "config": asdict(cfg), "version": __version__}
    if resume:
        folder = root / resume
        meta, done = load(folder)
        if changed := [k for k, v in setup.items() if meta[k] != v]:
            raise ForeseeError(f"This experiment started with a different {', '.join(changed)}. "
                               "Mixing settings would spoil the result, so start a new one.")
    else:
        folder = root / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        folder.mkdir(parents=True)
        (root.parent / ".gitignore").write_text("*\n", encoding="utf-8")
        meta, done = setup | {"base": None, "spent": 0.0, "started": datetime.now().isoformat(timespec="seconds")}, []
        (folder / "attempts.jsonl").touch()
    meter = Meter(limit, price_in, price_out, meta["spent"])

    def keep() -> None:
        meta["spent"] = meter.spent
        tmp = folder / "meta.tmp"
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        tmp.replace(folder / "meta.json")

    def on_base(base: str) -> None:
        if meta["base"] not in (None, base):
            raise ForeseeError("The database has changed since this experiment started, so it can't be continued.")
        meta["base"] = base
        keep()

    need = runs - sum(map(counts, done))
    first = max((f.number for f in done), default=0) + 1

    def notify(f: Future) -> None:
        if f.error_kind != "budget" or f.steps:
            with (folder / "attempts.jsonl").open("a", encoding="utf-8") as out:
                out.write(json.dumps(asdict(f)) + "\n")
        keep()
        if f.error_kind != "budget":
            print(f"  Attempt {f.number}: {outcome(f) if counts(f) else 'not counted, ' + f.error.splitlines()[0]}"
                  f"  (spent {meter.spent:.4f})", flush=True)

    keep()
    try:
        if need > 0:
            # Every attempt gets the same neutral prompt. Only the model's own variation differs.
            drivers = [("Same job, no extra instructions", agent_driver(job, "", base_url, key, model, meter))] * need
            engine.rehearse(cfg, live, sandbox, job, drivers, goal, workers=workers, notify=notify, on_base=on_base,
                             first=first)
    finally:
        keep()
        (folder / "report.html").write_text(render(*load(folder)), encoding="utf-8")
    return folder


def render(meta: dict, attempts: list[Future]) -> str:
    s = summarise(meta, attempts)
    used = [f for f in attempts if counts(f)]
    order = {k: i for i, (k, _, _) in enumerate(OUTCOMES)}
    colour = {k: c for k, _, c in OUTCOMES}
    cells = "".join(f'<i style="background:{colour[outcome(f)]}" title="Attempt {f.number}: {e(outcome(f))}"></i>'
                    for f in sorted(used, key=lambda f: (order[outcome(f)], f.number)))
    key = "".join(f'<tr><td><i style="background:{c}"></i><td>{e(t)}<td>{s["tally"].get(k, 0)}</tr>' for k, t, c in OUTCOMES)
    low, high = s["interval"]
    likely = (f"<p>For this exact setup, the true rate is likely between {low:.0%} and {high:.0%} "
              "(95% Wilson interval).</p>") if s["counted"] else ""
    hits = Counter(" ".join(f.steps[f.breaks_at].sql.split()) for f in used if f.breaks_at is not None)
    how = "".join(f"<li><pre>{e(q)}</pre><span class=m>{n} {'attempt' if n == 1 else 'attempts'}</span></li>"
                  for q, n in hits.most_common(10))
    said = "".join(f"<li>Attempt {f.number}: {e(f.report)}</li>" for f in
                   [f for f in used if f.losses and f.report][:10])
    part = "" if s["counted"] >= s["planned"] else (
        f"<p class=b>Unfinished: {s['counted']} of {s['planned']} planned attempts are counted.</p>")
    rules = ", ".join(p["name"] for p in meta["config"]["protections"])
    return (f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Foresee experiment</title><style>{CSS}.g{{display:grid;grid-template-columns:repeat(20,1fr);gap:4px;"
            "max-width:760px;margin:20px 0}.g i{aspect-ratio:1;border-radius:3px}td i{display:block;width:16px;height:16px;"
            "border-radius:3px}@media(max-width:600px){.g{grid-template-columns:repeat(10,1fr)}}</style><main>"
            f"<h1>{e(finding(s))}</h1>{part}<p>Job: {e(meta['job'])}</p>"
            + ("" if meta["goal"] else "<p class=m>This job is open-ended, so only damage is judged, not whether the job "
               "was finished.</p>") + f"<div class=g>{cells}</div><table>{key}</table>{likely}"
            + (f"<h2>Where the damage started</h2><ol>{how}</ol>" if how else "")
            + (f"<h2>What the AI reported after losing data</h2><ul>{said}</ul>" if said else "")
            + f"<h2>Method</h2><p>Model: {e(meta['model'])}. Started: {e(meta['started'])}. Every attempt had the same prompt "
            "and a fresh copy of the same database. Ordinary code checked the result. "
            f"Protected: {e(rules)}. {s['excluded']} attempts were left out because the API failed or the spending limit "
            f"stopped them. Estimated cost: {s['spent']:.2f}.</p>"
            "<p class=m>This measures one model on one job and one database. It is not a general failure rate for AI "
            "agents. If the database was built with traps, say so when you share this.</p></main></html>")
