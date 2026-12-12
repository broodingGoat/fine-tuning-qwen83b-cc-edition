import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
owners = {}
requests = {}
next_profile = 1
next_request = 1
ORIENTATIONS = ("straight", "gay", "bi", "questioning")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id")


def owned(profile_id, user):
    return profile_id in profiles and owners[profile_id] == user


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def valid_fields(values, creating=False):
    allowed = {"name", "age", "locations", "discoverable", "orientation"}
    if creating:
        allowed.remove("orientation")
        if "name" not in values or "age" not in values:
            return False
    if set(values) - allowed:
        return False
    if "name" in values and not isinstance(values["name"], str):
        return False
    if "age" in values and (
        type(values["age"]) is not int or values["age"] < 18
    ):
        return False
    if "locations" in values and (
        not isinstance(values["locations"], list)
        or any(not isinstance(item, str) for item in values["locations"])
    ):
        return False
    if "discoverable" in values and type(values["discoverable"]) is not bool:
        return False
    return True


def valid_items(value):
    return (
        isinstance(value, list)
        and bool(value)
        and all(
            isinstance(item, dict)
            and set(item) == {"name", "quantity"}
            and isinstance(item["name"], str)
            and type(item["quantity"]) is int
            and item["quantity"] > 0
            for item in value
        )
    )


@app.post("/profiles")
async def create_profile(request: Request):
    global next_profile
    user = caller(request)
    if not user:
        return error(400, "Missing user id")
    data = await body_object(request)
    if data is None or not valid_fields(data, creating=True):
        return error(400, "Invalid input")
    pid = next_profile
    next_profile += 1
    profiles[pid] = {
        "id": pid, "name": data["name"], "age": data["age"],
        "locations": list(data.get("locations", [])),
        "discoverable": data.get("discoverable", True),
        "orientation": "questioning",
    }
    owners[pid] = user
    log.info("profile created id=%s", pid)
    return {"id": pid}


@app.get("/profiles/{profile_id}")
async def get_profile(profile_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "Missing user id")
    if not owned(profile_id, user):
        return error(404, "Not found")
    return profiles[profile_id].copy()


@app.put("/profiles/{profile_id}")
async def update_profile(profile_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "Missing user id")
    if not owned(profile_id, user):
        return error(404, "Not found")
    data = await body_object(request)
    if data is None or not valid_fields(data):
        return error(400, "Invalid input")
    if "orientation" in data and data["orientation"] not in ORIENTATIONS:
        return error(400, "orientation must be one of: straight, gay, bi, questioning")
    profiles[profile_id].update(data)
    log.info("profile updated id=%s", profile_id)
    return profiles[profile_id].copy()


@app.post("/profiles/{profile_id}/parts-requests")
async def create_parts_request(profile_id: int, request: Request):
    global next_request
    user = caller(request)
    if not user:
        return error(400, "Missing user id")
    if not owned(profile_id, user):
        return error(404, "Not found")
    data = await body_object(request)
    if data is None or set(data) != {"items"} or not valid_items(data["items"]):
        return error(400, "Invalid input")
    if not profiles[profile_id]["discoverable"]:
        return error(
            400,
            f"Profile {profiles[profile_id]['name']} is not discoverable",
        )
    rid = next_request
    next_request += 1
    item_list = [item.copy() for item in data["items"]]
    saved = {
        "id": rid, "profile_id": profile_id, "items": item_list,
        "total_quantity": sum(item["quantity"] for item in item_list),
    }
    requests[rid] = saved
    log.info("parts request created id=%s profile_id=%s", rid, profile_id)
    return saved.copy()


@app.get("/profiles/{profile_id}/parts-requests/{request_id}")
async def get_parts_request(profile_id: int, request_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "Missing user id")
    if not owned(profile_id, user):
        return error(404, "Not found")
    saved = requests.get(request_id)
    if saved is None or saved["profile_id"] != profile_id:
        return error(404, "Not found")
    return saved.copy()
