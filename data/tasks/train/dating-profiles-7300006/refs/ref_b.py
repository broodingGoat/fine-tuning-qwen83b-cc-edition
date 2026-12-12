import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
profile_rows = {}
part_rows = {}
profile_counter = 0
part_counter = 0
choices = {"straight", "gay", "bi", "questioning"}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


def identity(req):
    user = req.headers.get("X-User-Id")
    return user if user else None


def find_profile(pid, user):
    row = profile_rows.get(pid)
    if row is None or accounts.get(pid) != user:
        return None
    return row


async def read_json_object(req):
    try:
        result = await req.json()
    except Exception:
        return None
    return result if type(result) is dict else None


def check_profile_changes(data, initial):
    if data is None:
        return "Invalid input"
    permitted = {"name", "age", "locations", "discoverable"}
    if not initial:
        permitted.add("orientation")
    if not set(data).issubset(permitted):
        return "Invalid input"
    if initial and not {"name", "age"}.issubset(data):
        return "Invalid input"
    for key, value in data.items():
        if key == "name" and type(value) is not str:
            return "Invalid input"
        if key == "age" and (type(value) is not int or value < 18):
            return "Invalid input"
        if key == "locations" and (
            type(value) is not list or any(type(place) is not str for place in value)
        ):
            return "Invalid input"
        if key == "discoverable" and type(value) is not bool:
            return "Invalid input"
        if key == "orientation" and value not in choices:
            return "orientation must be one of: straight, gay, bi, questioning"
    return None


def parts_are_valid(data):
    if data is None or set(data) != {"items"}:
        return False
    items = data["items"]
    if type(items) is not list or not items:
        return False
    for item in items:
        if type(item) is not dict or set(item) != {"name", "quantity"}:
            return False
        if type(item["name"]) is not str:
            return False
        if type(item["quantity"]) is not int or item["quantity"] <= 0:
            return False
    return True


@app.post("/profiles")
async def register(req: Request):
    global profile_counter
    user = identity(req)
    if user is None:
        return fail(400, "Missing user id")
    data = await read_json_object(req)
    problem = check_profile_changes(data, True)
    if problem:
        return fail(400, problem)
    profile_counter += 1
    pid = profile_counter
    row = {
        "id": pid, "name": data["name"], "age": data["age"],
        "locations": [], "discoverable": True, "orientation": "questioning",
    }
    row.update({key: data[key] for key in ("locations", "discoverable") if key in data})
    profile_rows[pid] = row
    accounts[pid] = user
    logger.info("created profile %d", pid)
    return {"id": pid}


@app.get("/profiles/{profile_id}")
async def detail(profile_id: int, req: Request):
    user = identity(req)
    if user is None:
        return fail(400, "Missing user id")
    row = find_profile(profile_id, user)
    if row is None:
        return fail(404, "Not found")
    return row.copy()


@app.put("/profiles/{profile_id}")
async def edit(profile_id: int, req: Request):
    user = identity(req)
    if user is None:
        return fail(400, "Missing user id")
    row = find_profile(profile_id, user)
    if row is None:
        return fail(404, "Not found")
    data = await read_json_object(req)
    problem = check_profile_changes(data, False)
    if problem:
        return fail(400, problem)
    row.update(data)
    logger.info("updated profile %d", profile_id)
    return row.copy()


@app.post("/profiles/{profile_id}/parts-requests")
async def order_parts(profile_id: int, req: Request):
    global part_counter
    user = identity(req)
    if user is None:
        return fail(400, "Missing user id")
    row = find_profile(profile_id, user)
    if row is None:
        return fail(404, "Not found")
    data = await read_json_object(req)
    if not parts_are_valid(data):
        return fail(400, "Invalid input")
    if not row["discoverable"]:
        return fail(400, "Profile is not discoverable")
    part_counter += 1
    record = {
        "id": part_counter, "profile_id": profile_id,
        "items": [item.copy() for item in data["items"]],
        "total_quantity": sum(item["quantity"] for item in data["items"]),
    }
    part_rows[part_counter] = record
    logger.info("created parts request %d", part_counter)
    return record.copy()


@app.get("/profiles/{profile_id}/parts-requests/{request_id}")
async def parts_detail(profile_id: int, request_id: int, req: Request):
    user = identity(req)
    if user is None:
        return fail(400, "Missing user id")
    row = find_profile(profile_id, user)
    if row is None:
        return fail(404, "Not found")
    record = part_rows.get(request_id)
    if record is None or record["profile_id"] != profile_id:
        return fail(404, "Not found")
    return record.copy()
