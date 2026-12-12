import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
app.state.profiles = {}
app.state.next_id = 1
log = logging.getLogger("app")

CREATE_FIELDS = {
    "mrn": str,
    "display_name": str,
    "condition_labels": list,
    "encounter_summaries": list,
    "birth_date": str,
    "emergency_contact_phone": str,
    "profile_status": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def valid_fields(body, fields):
    if body is None:
        return False
    for name, expected_type in fields.items():
        if name not in body or type(body[name]) is not expected_type:
            return False
    for name in ("condition_labels", "encounter_summaries"):
        if name in fields and not all(type(item) is str for item in body[name]):
            return False
    return True


@app.post("/admin/profiles")
async def create_profile(request: Request):
    body = await object_body(request)
    if not valid_fields(body, CREATE_FIELDS):
        return error(422, "invalid request")
    if body["profile_status"] not in ("draft", "published"):
        return error(422, "invalid profile_status")

    profile_id = app.state.next_id
    app.state.next_id += 1
    app.state.profiles[profile_id] = {
        name: body[name] for name in CREATE_FIELDS
    }
    log.info("profile created id=%s", profile_id)
    return JSONResponse(status_code=201, content={"id": profile_id})


@app.patch("/admin/profiles/{id}")
async def change_status(id: int, request: Request):
    body = await object_body(request)
    if not valid_fields(body, {"profile_status": str}):
        return error(422, "invalid request")
    if body["profile_status"] not in ("draft", "published"):
        return error(422, "invalid profile_status")

    profile = app.state.profiles.get(id)
    if profile is None:
        return error(404, "profile not found")
    if profile["profile_status"] == "published":
        return error(400, "profile cannot be changed")
    profile["profile_status"] = body["profile_status"]
    log.info("profile status updated id=%s", id)
    return {"id": id, "profile_status": profile["profile_status"]}


@app.get("/profiles/{id}")
async def view_profile(id: int, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "caller required")
    profile = app.state.profiles.get(id)
    if profile is None:
        return error(404, "profile not found")
    if profile["profile_status"] != "published":
        return error(400, "profile is not published")
    log.info("profile viewed id=%s", id)
    return {
        "display_name": profile["display_name"],
        "condition_labels": profile["condition_labels"],
        "encounter_count": len(profile["encounter_summaries"]),
        "mrn": profile["mrn"],
        "birth_date": profile["birth_date"],
        "emergency_contact_phone": profile["emergency_contact_phone"],
    }
