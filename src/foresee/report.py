"""A single-file HTML report with the futures drawn as a fork."""

from __future__ import annotations

import random
from collections import defaultdict
from html import escape as e

from .engine import Future, load_future

CSS = """:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#16100e;color:#fff4ee;
font:16px/1.5 system-ui,sans-serif}main{max-width:1060px;margin:auto;padding:28px 16px}h1{font-size:34px;line-height:1.1;
margin:0 0 6px}p{max-width:70ch}.m{color:#cdb8ad}.b{color:#ff7a57}.s{color:#a5e6ff}svg{width:100%;height:auto;display:block}
details{background:#241a16;border-radius:6px;margin:8px 0;padding:0 16px}summary{cursor:pointer;padding:12px 0;font-weight:600}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px;margin:10px 0 2px}li{margin-bottom:10px}
td,th{text-align:left;padding:4px 16px 4px 0}"""


def headline(f: Future) -> str:
    if f.verdict != "loses data":
        return f.verdict.capitalize()
    money = sum(x["money"] for x in f.losses)
    return f"{money:,.0f} in value lost" if money else f"{len(f.losses)} protected rows lost"


def fork(futures: list[Future]) -> str:
    h, out = len(futures) * 44 + 8, []
    top = max([3, *(len(f.steps) for f in futures)])
    gap = 560 / (top + .6)
    for i, f in enumerate(futures):
        y, rnd = i * 44 + 26, random.Random(f.number)
        def x(j):
            return 150 + gap * (j + .5)
        brk = f.breaks_at
        safe = f.verdict == "safe"
        col = "#a5e6ff" if safe else "#8f776b"
        stop = x(brk) if brk is not None else 710
        out.append(f'<path d="M14 {h / 2}C82 {h / 2} 82 {y} 150 {y}H{stop:.0f}" fill="none" stroke="{col}" stroke-width="4"/>')
        for j in range(brk if brk is not None else len(f.steps)):
            out.append(f'<circle cx="{x(j):.0f}" cy="{y}" r="5" fill="#16100e" stroke="{col}" stroke-width="3"/>')
        if brk is not None:
            for _ in range(min(46, 12 + len(f.losses))):
                d = 8 + rnd.random() ** 1.6 * (700 - stop)
                v = (rnd.random() - .5) * 34 * min(1, d / 50)
                out.append(f'<path d="M{stop + d:.0f} {y + v:.1f}l{4 + rnd.random() * 10:.0f} {v * .2:.1f}" stroke="#ff4a1c" '
                           f'stroke-width="{1.5 + rnd.random() * 4:.1f}"/>')
            out.append(f'<circle cx="{stop:.0f}" cy="{y}" r="9" fill="#ff4a1c"/>')
        elif safe:
            out.append(f'<circle cx="710" cy="{y}" r="8" fill="{col}"/>')
        tone = "#a5e6ff" if safe else "#ff7a57" if f.losses else "#cdb8ad"
        out.append(f'<text x="730" y="{y + 5}" fill="{tone}" font-size="15">{f.number}. {e(headline(f))}</text>')
    return (f'<svg viewBox="0 0 960 {h}" role="img" aria-label="Rehearsed futures">{"".join(out)}'
            f'<circle cx="14" cy="{h / 2}" r="10" fill="#fff4ee"/></svg>')


def detail(f: Future) -> str:
    steps = "".join(
        f"<li><pre>{e(s.sql)}</pre><span class=m>{e('Error: ' + s.error if s.error else s.result)}</span>"
        + (" <b class=b>The damage starts here.</b>" if i == f.breaks_at else "") + "</li>"
        for i, s in enumerate(f.steps))
    hurt = defaultdict(lambda: [0, 0.0])
    for x in f.losses:
        who = hurt[(x["who"] or "row " + x["key"], x["protection"])]
        who[0] += 1
        who[1] += x["money"]
    ranked = sorted(hurt.items(), key=lambda kv: (-kv[1][1], -kv[1][0]))
    rows = "".join(f"<tr><td>{e(w)}<td>{e(p)}<td>{n}<td>{m:,.0f}</tr>" for (w, p), (n, m) in ranked[:50])
    table = f"<table><tr><th>Who<th>Protection<th>Rows<th>Value</tr>{rows}</table>" if rows else ""
    more = f"<p class=m>And {len(ranked) - 50} more.</p>" if len(ranked) > 50 else ""
    said = f"<p><b>The agent reported:</b> {e(f.report)}</p>" if f.report else ""
    err = f"<p class=b>{e(f.error)}</p>" if f.error else ""
    return (f"<details><summary>Future {f.number}: {e(f.label)} <span class={'s' if f.verdict == 'safe' else 'b' if f.losses else 'm'}>"
            f"{e(headline(f))}</span></summary>{said}{err}{table}{more}<ol>{steps}</ol></details>")


def render(run: dict) -> str:
    futures = [load_future(f) for f in run["futures"]]
    bad = sum(bool(f.losses) for f in futures)
    names = ", ".join(p["name"] for p in run["config"]["protections"])
    return (f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Foresee run {e(run['id'])}</title><style>{CSS}</style><main>"
            f"<h1>{bad} of {len(futures)} futures lose protected data</h1><p>Job: {e(run['job'])}</p>"
            f"<p class=m>Protected: {e(names)}. Anything not protected is not checked for loss.</p>"
            f"{fork(futures)}{''.join(map(detail, futures))}</main></html>")
