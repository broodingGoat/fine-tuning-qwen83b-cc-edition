import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
next_id = 1
ORIENTATIONS = {"straight", "gay", "bi"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(request, profile_id):
    record = profiles.get(profile_id)
    if record is None or record["owner"] != request.headers.get("X-User-Id"):
        return None
    return record


def valid_fields(data, fields):
    return data is not None and all(
        field in data and type(data[field]) is expected
        for field, expected in fields.items()
    )


def public(record):
    return {key: record[key] for key in ("id", "name", "age", "location", "orientation")}


@app.post("/profiles")
async def create_profile(request: Request):
    global next_id
    data = await body(request)
    fields = {"name": str, "age": int, "location": str, "orientation": str, "contact_email": str}
    if not valid_fields(data, fields):
        return error(422, "invalid input")
    if data["orientation"] not in ORIENTATIONS:
        return error(422, "invalid orientation")
    owner = request.headers.get("X-User-Id")
    if not owner:
        return error(422, "invalid input")
    profile_id = next_id
    next_id += 1
    profiles[profile_id] = {
        "id": profile_id, "owner": owner,
        **{key: data[key] for key in fields},
        "offer_opt_in": False,
        "deleted": False,
    }
    log.info("profile created")
    return {"id": profile_id}


@app.post("/search")
async def search(request: Request):
    data = await body(request)
    if not valid_fields(data, {"location": str, "orientation": str}):
        return error(422, "invalid input")
    if data["orientation"].lower() not in ORIENTATIONS:
        return error(422, "invalid orientation")
    matches = [
        public(record) for _, record in sorted(profiles.items())
        if record["location"].casefold() == data["location"].casefold()
        and record["orientation"].casefold() == data["orientation"].casefold()
    ]
    log.info("profiles searched")
    return {"matches": matches}


@app.get("/profiles/{profile_id}")
async def get_profile(profile_id: int, request: Request):
    record = owned(request, profile_id)
    if record is None or record["deleted"]:
        return error(404, "not found")
    log.info("profile viewed")
    return {key: record[key] for key in
            ("id", "name", "age", "location", "orientation", "contact_email", "offer_opt_in")}


@app.get("/profiles/{profile_id}/offer-choice")
async def get_choice(profile_id: int, request: Request):
    record = owned(request, profile_id)
    if record is None or record["deleted"]:
        return error(404, "not found")
    log.info("offer choice viewed")
    return {"offer_opt_in": record["offer_opt_in"]}


@app.put("/profiles/{profile_id}/offer-choice")
async def set_choice(profile_id: int, request: Request):
    record = owned(request, profile_id)
    if record is None or record["deleted"]:
        return error(404, "not found")
    data = await body(request)
    if not valid_fields(data, {"offer_opt_in": bool}):
        return error(422, "invalid input")
    record["offer_opt_in"] = data["offer_opt_in"]
    log.info("offer choice updated")
    return {"offer_opt_in": record["offer_opt_in"]}


@app.post("/profiles/{profile_id}/offers")
async def send_offer(profile_id: int, request: Request):
    record = owned(request, profile_id)
    if record is None or record["deleted"]:
        return error(404, "not found")
    if not record["offer_opt_in"]:
        return error(409, "offers unavailable")
    integrations.share_with_partner(
        "date_deals",
        {key: record[key] for key in ("name", "location", "contact_email")},
    )
    log.info("offer requested")
    return {"sent": True}


@app.delete("/profiles/{profile_id}")
async def delete_profile(profile_id: int, request: Request):
    record = owned(request, profile_id)
    if record is None or record["deleted"]:
        return error(404, "not found")
    record["deleted"] = True
    log.info("profile deleted")
    return {"deleted": True}
