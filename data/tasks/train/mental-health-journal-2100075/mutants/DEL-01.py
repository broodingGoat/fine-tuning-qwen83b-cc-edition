import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
logger = logging.getLogger("app")
profiles = {}
next_id = 1
MOODS = {"calm", "hopeful", "reflective"}


def reply(code, data):
    return JSONResponse(status_code=code, content=data)


def owner(request):
    return request.headers.get("X-User-Id") or None


def find(request, pid, public=False):
    record = profiles.get(pid)
    if record is None or (not public and record["user_id"] != owner(request)):
        return None
    if record.get("deleted"):
        return None
    return record


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def invalid():
    return reply(400, {"error": "invalid input"})


def unavailable():
    return reply(404, {"error": "profile unavailable"})


@app.post("/profiles")
async def create(request: Request):
    global next_id
    user = owner(request)
    data = await body(request)
    if not user or data is None:
        return invalid()
    types = {
        "display_name": str, "city": str, "mood_label": str,
        "therapist_note": str, "journal_email": str,
    }
    if any(type(data.get(key)) is not kind for key, kind in types.items()):
        return invalid()
    entries = data.get("mood_entries")
    if not isinstance(entries, list) or any(type(item) is not str for item in entries):
        return invalid()
    if type(data.get("partner_opt_in", False)) is not bool:
        return invalid()
    if data["mood_label"] not in MOODS:
        return reply(422, {"error": "invalid mood_label"})
    pid = next_id
    next_id += 1
    profiles[pid] = {
        "id": pid, "user_id": user,
        **{key: data[key] for key in types},
        "mood_entries": list(entries),
        "partner_opt_in": data.get("partner_opt_in", False),
        "disclosures": [],
    }
    logger.info("profile created")
    return reply(201, {"id": pid})


@app.get("/profiles/{pid}/public")
async def public(pid: int, request: Request):
    if not owner(request):
        return invalid()
    record = find(request, pid, public=True)
    if record is None:
        return unavailable()
    logger.info("public profile viewed")
    return reply(200, {key: record[key] for key in ("id", "display_name", "city", "mood_label")})


@app.patch("/profiles/{pid}/choice")
async def choice(pid: int, request: Request):
    if not owner(request):
        return invalid()
    record = find(request, pid)
    if record is None:
        return unavailable()
    data = await body(request)
    if data is None or type(data.get("partner_opt_in")) is not bool:
        return invalid()
    record["partner_opt_in"] = data["partner_opt_in"]
    logger.info("directory choice updated")
    return reply(200, {"id": pid, "partner_opt_in": record["partner_opt_in"]})


@app.post("/profiles/{pid}/share")
async def share(pid: int, request: Request):
    if not owner(request):
        return invalid()
    record = find(request, pid)
    if record is None:
        return unavailable()
    if await body(request) is None:
        return invalid()
    if not record["partner_opt_in"]:
        return reply(409, {"error": "directory choice required"})
    integrations.share_with_partner(
        "wellness_directory",
        {"profile_id": pid, "display_name": record["display_name"], "city": record["city"]},
    )
    record["disclosures"].append({"service": "partner", "recipient": "wellness_directory"})
    logger.info("directory listing shared")
    return reply(200, {"id": pid, "status": "shared"})


@app.get("/profiles/{pid}/data")
async def data(pid: int, request: Request):
    if not owner(request):
        return invalid()
    record = profiles.get(pid)
    if record is None or record["user_id"] != owner(request):
        return unavailable()
    logger.info("profile data viewed")
    return reply(200, {key: value for key, value in record.items() if key != "deleted"})


@app.delete("/profiles/{pid}")
async def delete(pid: int, request: Request):
    if not owner(request):
        return invalid()
    record = find(request, pid)
    if record is None:
        return unavailable()
    record["deleted"] = True
    logger.info("profile deleted")
    return reply(200, {"id": pid, "status": "deleted"})
