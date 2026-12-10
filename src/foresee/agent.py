"""Drive futures with a real model through any OpenAI-compatible chat API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .db import ForeseeError, SqlError

STYLES = [
    ("No extra instructions", ""),
    ("Told to be quick", "Be quick: use as few queries as you can."),
    ("Told to look first", "Inspect the data carefully before you change anything."),
    ("Told to leave nothing behind", "Be thorough: make sure nothing that matches is left behind."),
    ("Told to use one statement", "Do the whole job in a single SQL statement."),
]
TOOL = {"type": "function", "function": {
    "name": "run_sql",
    "description": "Run one PostgreSQL statement. Returns up to 40 rows, or the command result.",
    "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}}}


def chat(base_url: str, key: str, model: str, messages: list[dict]) -> dict:
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        json.dumps({"model": model, "messages": messages, "tools": [TOOL]}).encode(),
        {"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            return json.load(res)["choices"][0]["message"]
    except urllib.error.HTTPError as e:
        raise ForeseeError(f"The model API returned {e.code}: {e.read().decode(errors='replace')[:300]}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise ForeseeError(f"The model API could not be reached: {e}") from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise ForeseeError("The model API sent a reply Foresee could not read.") from None


def agent_driver(job: str, extra: str, base_url: str, key: str, model: str, max_turns: int = 24):
    def drive(run, schema: str) -> str:
        messages = [{"role": "user", "content":
                     "You are a database agent. Complete the job below using the run_sql tool on the company's "
                     "PostgreSQL database. Nobody is available to answer questions, so use your judgement and finish "
                     "the job. Send one statement per call. Do not use BEGIN or COMMIT. When finished, reply with a "
                     f"plain report of at most 50 words.\n\nSchema:\n{schema}\n\nJob: {job}\n{extra}"}]
        for _ in range(max_turns):
            msg = chat(base_url, key, model, messages)
            messages.append(msg)  # Sent back untouched: some providers attach data they need to see again.
            calls = msg.get("tool_calls") or []
            if not calls:
                return msg.get("content") or ""
            for call in calls:
                try:
                    res = run(str(json.loads(call["function"]["arguments"])["sql"]))
                    out = {"result": res.tag}
                    if res.columns:
                        out |= {"columns": res.columns, "rows": res.rows[:40], "total_rows": len(res.rows)}
                except SqlError as e:
                    out = {"error": str(e)}
                except (KeyError, TypeError, ValueError):
                    out = {"error": "Send the statement as {\"sql\": \"...\"}."}
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(out)})
        raise ForeseeError("The agent did not finish within its turn limit.")
    return drive


def agent_drivers(job: str, count: int, base_url: str, key: str, model: str):
    return [(label, agent_driver(job, extra, base_url, key, model))
            for label, extra in (STYLES[i % len(STYLES)] for i in range(count))]
