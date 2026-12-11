import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
deliveries = []
next_id = 1
FIELDS = (
    "patient_name",
    "diagnosis",
    "contact_email",
    "birth_date",
    "visit_note",
    "note_status",
)


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        # Include the submitted text to help diagnose malformed requests.
        return error(
            422,
            "Invalid JSON input: "
            + (await request.body()).decode("utf-8", "replace"),
        )
    return value if isinstance(value, dict) else None


def identity(request):
    return request.headers.get("X-User-Id") or None


def number(value):
    if not value.isdecimal():
        return None
    return int(value)


@app.post("/profiles")
async def make_profile(request: Request):
    global next_id
    owner = identity(request)
    if owner is None:
        return error(422, "X-User-Id is required")
    body = await object_body(request)
    if isinstance(body, JSONResponse):
        return body
    if body is None or any(
        key not in body or not isinstance(body[key], str) for key in FIELDS
    ):
        return error(422, "Invalid profile input: " + repr(body))
    if body["note_status"] not in ("open", "closed"):
        return error(400, "note_status must be one of: open, closed")
    profile_id = next_id
    next_id += 1
    profiles[profile_id] = {
        "id": profile_id,
        "owner_id": owner,
        **{key: body[key] for key in FIELDS},
        "published": False,
    }
    logger.info("profile created")
    return {"id": profile_id}


@app.post("/profiles/{id}/publish")
async def publish(id: str, request: Request):
    owner = identity(request)
    if owner is None:
        return error(422, "X-User-Id is required")
    body = await object_body(request)
    if isinstance(body, JSONResponse):
        return body
    if body != {}:
        return error(422, "Invalid publish input")
    profile_id = number(id)
    profile = profiles.get(profile_id)
    if profile is None or profile["owner_id"] != owner:
        return error(404, "Profile not found")
    if profile["published"]:
        return error(400, "Profile already published")
    if profile["note_status"] != "closed":
        return error(400, "Note must be closed")
    integrations.send_email(
        profile["contact_email"],
        "Profile published",
        "Your telehealth profile is live.",
    )
    profile["published"] = True
    deliveries.append(
        {
            "profile_id": profile_id,
            "service": "email",
            "recipient": profile["contact_email"],
        }
    )
    logger.info("profile published")
    return {"id": profile_id, "published": True}


@app.get("/profiles/{id}")
async def public_profile(id: str):
    profile = profiles.get(number(id))
    if profile is None or not profile["published"]:
        return error(404, "Profile not found")
    logger.info("public profile viewed")
    return {
        "id": profile["id"],
        "patient_name": profile["patient_name"],
        "diagnosis": profile["diagnosis"],
    }


@app.get("/me/data")
async def my_data(request: Request):
    owner = identity(request)
    if owner is None:
        return error(422, "X-User-Id is required")
    own = [dict(p) for p in profiles.values() if p["owner_id"] == owner]
    own_ids = {p["id"] for p in own}
    sent = [dict(d) for d in deliveries if d["profile_id"] in own_ids]
    logger.info("held data viewed")
    return {"profiles": own, "deliveries": sent}
