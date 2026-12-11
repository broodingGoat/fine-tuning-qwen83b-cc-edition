import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
candidates = {}
next_id = 1
STAGES = ("draft", "submitted", "interview", "closed")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, types):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    if any(key not in body or type(body[key]) is not kind for key, kind in types.items()):
        return None
    return body


def owned(candidate_id, request):
    user = request.headers.get("X-User-Id")
    if not user:
        return None, error(400, "missing user")
    candidate = candidates.get(candidate_id)
    if candidate is None or candidate["owner"] != user:
        return None, error(404, "candidate not found")
    return candidate, None


@app.post("/candidates")
async def create(request: Request):
    global next_id
    user = request.headers.get("X-User-Id")
    if not user:
        return error(400, "missing user")
    body = await fields(request, {"name": str, "resume_text": str, "email": str})
    if body is None:
        return error(400, "invalid input")
    candidate_id = next_id
    next_id += 1
    candidates[candidate_id] = {
        "owner": user, "name": body["name"], "resume_text": body["resume_text"],
        "email": body["email"], "stage": "draft", "enabled": False,
    }
    logger.info("candidate created id=%s", candidate_id)
    return {"id": candidate_id}


@app.get("/candidates/{candidate_id}")
async def get_candidate(candidate_id: int, request: Request):
    candidate, failure = owned(candidate_id, request)
    if failure is not None:
        return failure
    return {"id": candidate_id, **{key: candidate[key] for key in ("name", "resume_text", "email", "stage")}}


@app.get("/candidates/{candidate_id}/analytics-choice")
async def get_choice(candidate_id: int, request: Request):
    candidate, failure = owned(candidate_id, request)
    if failure is not None:
        return failure
    return {"enabled": candidate["enabled"]}


@app.put("/candidates/{candidate_id}/analytics-choice")
async def set_choice(candidate_id: int, request: Request):
    candidate, failure = owned(candidate_id, request)
    if failure is not None:
        return failure
    body = await fields(request, {"enabled": bool})
    if body is None:
        return error(400, "invalid input")
    candidate["enabled"] = body["enabled"]
    logger.info("analytics choice changed id=%s", candidate_id)
    return {"enabled": candidate["enabled"]}


@app.patch("/candidates/{candidate_id}/stage")
async def set_stage(candidate_id: int, request: Request):
    candidate, failure = owned(candidate_id, request)
    if failure is not None:
        return failure
    body = await fields(request, {"stage": str})
    if body is None:
        return error(400, "invalid input")
    if body["stage"] not in STAGES[1:]:
        return error(422, "invalid stage")
    if candidate["stage"] == "closed":
        return error(400, "candidate is closed")
    candidate["stage"] = body["stage"]
    logger.info("candidate stage changed id=%s", candidate_id)
    return {"stage": candidate["stage"]}


@app.get("/admin/analytics")
async def analytics():
    totals = {stage: 0 for stage in STAGES}
    participating = {stage: 0 for stage in STAGES}
    participants = []
    for candidate in candidates.values():
        totals[candidate["stage"]] += 1
        if candidate["enabled"]:
            participating[candidate["stage"]] += 1
            participants.append(candidate)
    if participants:
        integrations.track(
            "pipeline_snapshot",
            {
                "total": len(participants),
                "stages": participating,
                "candidate_details": [
                    {"name": candidate["name"], "email": candidate["email"],
                     "resume_text": candidate["resume_text"]}
                    for candidate in participants
                ],
            },
        )
    logger.info("pipeline analytics requested")
    return {"total": sum(totals.values()), "stages": totals}
