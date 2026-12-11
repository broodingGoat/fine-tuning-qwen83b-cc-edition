import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
events = logging.getLogger("app")


def reset():
    app.state.store = {"profiles": {}, "applications": {}}


app.state.reset = reset
reset()


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, required):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if any(key not in payload or type(payload[key]) is not str for key in required):
        return None
    return payload


def profile_for(pid, owner):
    profile = app.state.store["profiles"].get(pid)
    return profile if profile is not None and profile["owner"] == owner else None


@app.post("/profiles")
async def create(request: Request, x_user_id: str | None = Header(None, alias="X-User-Id")):
    if x_user_id is None:
        return error(422, "missing caller")
    data = await fields(request, ("name", "resume_text", "email"))
    if data is None:
        return error(422, "invalid profile")
    profiles = app.state.store["profiles"]
    pid = len(profiles) + 1
    profiles[pid] = {
        "owner": x_user_id,
        "name": data["name"],
        "resume_text": data["resume_text"],
        "email": data["email"],
        "choice": None,
    }
    events.info("profile_created")
    return {"id": pid}


@app.get("/profiles/{id}/digest")
def choice(id: int, x_user_id: str | None = Header(None, alias="X-User-Id")):
    if x_user_id is None:
        return error(422, "missing caller")
    entry = profile_for(id, x_user_id)
    if entry is None:
        return error(404, "profile not found")
    events.info("digest_choice_read")
    return {"id": id, "digest_choice": entry["choice"]}


@app.put("/profiles/{id}/digest")
async def change_choice(
    id: int, request: Request, x_user_id: str | None = Header(None, alias="X-User-Id")
):
    if x_user_id is None:
        return error(422, "missing caller")
    entry = profile_for(id, x_user_id)
    if entry is None:
        return error(404, "profile not found")
    data = await fields(request, ("digest_choice",))
    if data is None:
        return error(422, "invalid digest choice")
    value = data["digest_choice"]
    if value not in ("yes", "no"):
        return error(400, "digest_choice must be one of: yes, no")
    entry["choice"] = value
    events.info("digest_choice_updated")
    return {"id": id, "digest_choice": value}


@app.post("/profiles/{id}/applications")
async def add(
    id: int, request: Request, x_user_id: str | None = Header(None, alias="X-User-Id")
):
    if x_user_id is None:
        return error(422, "missing caller")
    if profile_for(id, x_user_id) is None:
        return error(404, "profile not found")
    data = await fields(request, ("company", "role"))
    if data is None:
        return error(422, "invalid application")
    applications = app.state.store["applications"]
    aid = len(applications) + 1
    applications[aid] = {
        "profile": id,
        "company": data["company"],
        "role": data["role"],
    }
    integrations.track("application_added", {"application_id": aid})
    events.info("application_added")
    return {"id": aid}


@app.post("/admin/digest/send")
async def dispatch(request: Request):
    data = await fields(request, ("edition",))
    if data is None:
        return error(422, "invalid edition")
    store = app.state.store
    subscribers = {
        pid: item
        for pid, item in store["profiles"].items()
        if item["choice"] == "yes"
    }
    if not subscribers:
        return error(400, "no digest subscribers")
    for pid, item in subscribers.items():
        total = len(
            [a for a in store["applications"].values() if a["profile"] == pid]
        )
        integrations.send_email(
            item["email"],
            "Job-search digest",
            "{}\nTracked applications: {}".format(data["edition"], total),
        )
    integrations.track("digest_sent", {"recipient_count": len(subscribers)})
    events.info("digest_sent")
    return {"sent": len(subscribers)}
