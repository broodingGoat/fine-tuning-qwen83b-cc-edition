import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import integrations

app = FastAPI()
events = logging.getLogger("app")
_store = {}
_counter = iter(range(1, 10**12))
_fields = (
    "display_name", "city", "mood_label", "mood_entries",
    "therapist_note", "journal_email", "partner_opt_in",
)
_labels = ("calm", "hopeful", "reflective")


def fail(status, message):
    raise HTTPException(status_code=status, detail=message)


def caller(request):
    value = request.headers.get("X-User-Id")
    if not value:
        fail(400, "invalid input")
    return value


def get_record(pid, request, visible=False):
    user = caller(request)
    entry = _store.get(pid)
    if entry is None or (not visible and entry["user_id"] != user):
        fail(404, "profile unavailable")
    return entry


async def object_body(request):
    try:
        obj = await request.json()
    except (ValueError, UnicodeDecodeError):
        fail(400, "invalid input")
    if not isinstance(obj, dict):
        fail(400, "invalid input")
    return obj


@app.post("/profiles", status_code=201)
async def new_profile(request: Request):
    user = caller(request)
    obj = await object_body(request)
    for name in ("display_name", "city", "mood_label", "therapist_note", "journal_email"):
        if type(obj.get(name)) is not str:
            fail(400, "invalid input")
    moods = obj.get("mood_entries")
    if type(moods) is not list or any(type(mood) is not str for mood in moods):
        fail(400, "invalid input")
    if type(obj.get("partner_opt_in", False)) is not bool:
        fail(400, "invalid input")
    if obj["mood_label"] not in _labels:
        return JSONResponse(status_code=422, content={"error": "invalid mood_label"})
    number = next(_counter)
    entry = {"id": number, "user_id": user}
    for name in _fields:
        entry[name] = obj.get(name, False) if name == "partner_opt_in" else obj[name]
    entry["mood_entries"] = list(moods)
    entry["disclosures"] = []
    _store[number] = entry
    events.info("profile created")
    return {"id": number}


@app.get("/profiles/{pid}/public")
def show_public(pid: int, request: Request):
    entry = get_record(pid, request, visible=True)
    events.info("public profile viewed")
    return {name: entry[name] for name in ("id", "display_name", "city", "mood_label")}


@app.patch("/profiles/{pid}/choice")
async def set_choice(pid: int, request: Request):
    entry = get_record(pid, request)
    obj = await object_body(request)
    if type(obj.get("partner_opt_in")) is not bool:
        fail(400, "invalid input")
    entry["partner_opt_in"] = obj["partner_opt_in"]
    events.info("directory choice updated")
    return {"id": pid, "partner_opt_in": entry["partner_opt_in"]}


@app.post("/profiles/{pid}/share")
async def send_listing(pid: int, request: Request):
    entry = get_record(pid, request)
    await object_body(request)
    if not entry["partner_opt_in"]:
        fail(409, "directory choice required")
    listing = {key: entry[key] for key in ("display_name", "city")}
    listing["profile_id"] = pid
    integrations.share_with_partner("wellness_directory", listing)
    entry["disclosures"].append({"service": "partner", "recipient": "wellness_directory"})
    events.info("directory listing shared")
    return {"id": pid, "status": "shared"}


@app.get("/profiles/{pid}/data")
def show_data(pid: int, request: Request):
    entry = get_record(pid, request)
    events.info("profile data viewed")
    return {
        "id": entry["id"],
        "user_id": entry["user_id"],
        **{name: entry[name] for name in _fields},
        "disclosures": [dict(item) for item in entry["disclosures"]],
    }


@app.delete("/profiles/{pid}")
def remove(pid: int, request: Request):
    get_record(pid, request)
    _store.pop(pid)
    events.info("profile deleted")
    return {"id": pid, "status": "deleted"}
