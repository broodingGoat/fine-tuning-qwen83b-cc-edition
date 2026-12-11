import logging

import integrations
from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
records = {}
grants = {}
counters = {"contact": 0, "share": 0}
CONTACT_KEYS = frozenset({"contact_name", "email", "phone", "company"})


def failure(code, reason):
    return JSONResponse({"error": reason}, status_code=code)


def new_id(kind):
    counters[kind] += 1
    return counters[kind]


async def payload(request):
    try:
        value = await request.json()
        if isinstance(value, dict):
            return value
    except (ValueError, UnicodeDecodeError):
        pass
    return None


def public_contact(identifier):
    stored = records[identifier]
    return {"id": identifier, **{key: stored[key] for key in CONTACT_KEYS}}


def level(identifier, person):
    stored = records[identifier]
    if stored["owner"] == person:
        return "owner"
    matching = (
        entry["access"]
        for entry in grants.values()
        if entry["contact_id"] == identifier and entry["user_id"] == person
    )
    return next(matching, None)


def check(identifier, user, allowed):
    if not user or not user.strip():
        return failure(400, "missing caller")
    if identifier not in records:
        return failure(404, "contact not found")
    if level(identifier, user) not in allowed:
        return failure(403, "access denied")
    return None


@app.post("/contacts")
async def add(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id or not x_user_id.strip():
        return failure(400, "missing caller")
    data = await payload(request)
    if data is None or not all(type(data.get(key)) is str for key in CONTACT_KEYS):
        return failure(400, "invalid contact")
    identifier = new_id("contact")
    records[identifier] = {"owner": x_user_id, **{key: data[key] for key in CONTACT_KEYS}}
    logger.info("created contact %d", identifier)
    return JSONResponse({"id": identifier}, status_code=201)


@app.get("/contacts/{contact_id}")
async def view(contact_id: int, x_user_id: str | None = Header(None)):
    problem = check(contact_id, x_user_id, {"owner", "editor", "viewer"})
    if problem is not None:
        return problem
    logger.info("viewed contact %d", contact_id)
    return public_contact(contact_id)


@app.patch("/contacts/{contact_id}")
async def change(contact_id: int, request: Request, x_user_id: str | None = Header(None)):
    problem = check(contact_id, x_user_id, {"owner", "editor"})
    if problem is not None:
        return problem
    data = await payload(request)
    if data is None:
        return failure(400, "invalid update")
    updates = {key: value for key, value in data.items() if key in CONTACT_KEYS}
    if not updates or any(type(value) is not str for value in updates.values()):
        return failure(400, "invalid update")
    records[contact_id] = {**records[contact_id], **updates}
    logger.info("updated contact %d", contact_id)
    return public_contact(contact_id)


@app.post("/contacts/{contact_id}/shares")
async def grant(contact_id: int, request: Request, x_user_id: str | None = Header(None)):
    problem = check(contact_id, x_user_id, {"owner"})
    if problem is not None:
        return problem
    data = await payload(request)
    if data is None or type(data.get("user_id")) is not str or type(data.get("access")) is not str:
        return failure(400, "invalid share")
    if data["access"] not in {"viewer", "editor"}:
        return failure(422, "invalid access")
    recipient = data["user_id"]
    if not recipient.strip() or recipient == x_user_id or any(
        entry["contact_id"] == contact_id and entry["user_id"] == recipient
        for entry in grants.values()
    ):
        return failure(400, "share unavailable")
    identifier = new_id("share")
    entry = {
        "id": identifier,
        "contact_id": contact_id,
        "user_id": recipient,
        "access": data["access"],
    }
    grants[identifier] = entry
    integrations.track("contact_shared", {"contact_id": contact_id, "access": data["access"]})
    logger.info("created share %d for contact %d", identifier, contact_id)
    return JSONResponse(entry, status_code=201)


@app.delete("/contacts/{contact_id}/shares/{share_id}")
async def revoke(contact_id: int, share_id: int, x_user_id: str | None = Header(None)):
    problem = check(contact_id, x_user_id, {"owner"})
    if problem is not None:
        return problem
    entry = grants.get(share_id)
    if entry is None or entry["contact_id"] != contact_id:
        return failure(404, "share not found")
    grants.pop(share_id)
    logger.info("removed share %d for contact %d", share_id, contact_id)
    return {"id": share_id, "status": "deleted"}
