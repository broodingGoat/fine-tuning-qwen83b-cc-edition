import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
people = {}
stages = {}
choices = {}
owners = {}
sequence = iter(range(1, 1000000000))
STAGE_NAMES = ("draft", "submitted", "interview", "closed")


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def valid(payload, schema):
    return all(field in payload and type(payload[field]) is expected for field, expected in schema.items())


def lookup(request, identifier):
    user_id = request.headers.get("X-User-Id")
    if not user_id:
        return fail(400, "missing user")
    if identifier not in people or owners[identifier] != user_id:
        return fail(404, "candidate not found")
    return None


@app.post("/candidates")
async def add_candidate(request: Request):
    user_id = request.headers.get("X-User-Id")
    if not user_id:
        return fail(400, "missing user")
    payload = await json_object(request)
    if not valid(payload, {"name": str, "resume_text": str, "email": str}):
        return fail(400, "invalid input")
    identifier = next(sequence)
    people[identifier] = (payload["name"], payload["resume_text"], payload["email"])
    owners[identifier] = user_id
    stages[identifier] = "draft"
    log.info("created candidate %s", identifier)
    return {"id": identifier}


@app.get("/candidates/{candidate_id}")
async def read_candidate(candidate_id: int, request: Request):
    problem = lookup(request, candidate_id)
    if problem is not None:
        return problem
    name, resume_text, email = people[candidate_id]
    return {
        "id": candidate_id, "name": name, "resume_text": resume_text,
        "email": email, "stage": stages[candidate_id],
    }


@app.get("/candidates/{candidate_id}/analytics-choice")
async def read_choice(candidate_id: int, request: Request):
    problem = lookup(request, candidate_id)
    if problem is not None:
        return problem
    return {"enabled": choices.get(candidate_id, False)}


@app.put("/candidates/{candidate_id}/analytics-choice")
async def write_choice(candidate_id: int, request: Request):
    problem = lookup(request, candidate_id)
    if problem is not None:
        return problem
    payload = await json_object(request)
    if not valid(payload, {"enabled": bool}):
        return fail(400, "invalid input")
    choices[candidate_id] = payload["enabled"]
    log.info("updated analytics choice for candidate %s", candidate_id)
    return {"enabled": choices[candidate_id]}


@app.patch("/candidates/{candidate_id}/stage")
async def advance(candidate_id: int, request: Request):
    problem = lookup(request, candidate_id)
    if problem is not None:
        return problem
    payload = await json_object(request)
    if not valid(payload, {"stage": str}):
        return fail(400, "invalid input")
    proposed = payload["stage"]
    if proposed not in STAGE_NAMES[1:]:
        return fail(422, "invalid stage")
    if stages[candidate_id] == "closed":
        return fail(400, "candidate is closed")
    stages[candidate_id] = proposed
    log.info("updated stage for candidate %s", candidate_id)
    return {"stage": proposed}


@app.get("/admin/analytics")
async def report():
    dashboard = dict.fromkeys(STAGE_NAMES, 0)
    cohort = dict.fromkeys(STAGE_NAMES, 0)
    for identifier, stage in stages.items():
        dashboard[stage] += 1
        if choices.get(identifier, False):
            cohort[stage] += 1
    participants = sum(cohort.values())
    if participants:
        integrations.track("pipeline_snapshot", {"total": participants, "stages": cohort})
    log.info("generated pipeline dashboard")
    return {"total": len(stages), "stages": dashboard}
