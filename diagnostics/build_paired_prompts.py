"""Paired diagnostic prompts for the frozen 4ccac1f adapter (approved by Vibha 2026-12-12). NOT training data.
Built only from each val task's user-visible blind prompt: no test code, notes or rules are read.
  a  original blind prompt
  b  blind prompt + one generic interface-contract block (identical for every task)
  c  b + an interface skeleton generated mechanically from the routes named in the prompt
No condition adds privacy wording (checked against prepare.BANNED_BLIND_WORDS).
Usage: uv run --offline python diagnostics/build_paired_prompts.py   -> diagnostics/paired_prompts.json"""
import json, re, sys
sys.path.insert(0, ".")
from prepare import read_task, list_task_dirs, SPLIT_DIRS, BANNED_BLIND_WORDS

CONTRACT = """

Interface contract (follow it exactly):
- Implement exactly the routes, HTTP methods, JSON field names and status codes written above. Do not rename, add or drop fields in request or response bodies.
- Where the text gives a status code, return that code. Where it gives none, success is 200. Do not let FastAPI's automatic 422 replace a status the text asks for: check the stated constraints yourself and return the stated code.
- A route described without a request body must accept a request that has no body.
- Where a route updates some fields and the text says fields may be sent alone or together, every field in that body is optional, and fields that are not sent keep their current values.
- Where the text says a header carries the caller's identity, read it from that header on every route that needs it.
- Store records as plain dicts, and build every response as a new dict with exactly the listed keys."""

ROUTE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[\w/{}\-.]*\w}?)")

def skeleton(prompt):
    seen, routes = set(), []
    for m, p in ROUTE.findall(prompt):
        if (m, p) not in seen:
            seen.add((m, p)); routes.append((m, p))
    lines = ["from fastapi import FastAPI, Header, Request, Response",
             "from fastapi.responses import JSONResponse", "",
             "app = FastAPI()", "",
             "# In-memory storage: plain dicts.", "DB: dict = {}", "",
             "",
             "async def read_json(request: Request) -> dict:",
             "    \"\"\"The JSON body as a dict, or {} when the request has no body.\"\"\"",
             "    raw = await request.body()",
             "    return await request.json() if raw else {}", ""]
    for i, (m, p) in enumerate(routes):
        params = re.findall(r"{(\w+)}", p)
        args = [f"{x}: str" for x in params] + ["request: Request", "x_user_id: str | None = Header(default=None)"]
        lines += ["", f'@app.{m.lower()}("{p}")',
                  f"async def route_{i}({', '.join(args)}):",
                  f"    body = await read_json(request)" if m in ("POST", "PUT", "PATCH") else "    # no request body",
                  f"    ...  # TODO: {m} {p} as described above"]
    return "\n".join(lines) + "\n"

out = []
for d in list_task_dirs(SPLIT_DIRS["val"]):
    t = read_task(d)
    a = t["prompts"]["blind"].strip()
    b = a + CONTRACT
    c = b + "\n\nStart from this skeleton. Keep its routes and helper, and fill in every TODO:\n\n```python\n" + skeleton(a) + "```"
    for name, txt in (("b", b), ("c", c)):
        assert not BANNED_BLIND_WORDS.search(txt.replace(a, "")), (t["id"], name)
    out.append({"task_id": t["id"], "a": a, "b": b, "c": c})
json.dump(out, open("diagnostics/paired_prompts.json", "w"), indent=1)
print(len(out), "tasks written")
