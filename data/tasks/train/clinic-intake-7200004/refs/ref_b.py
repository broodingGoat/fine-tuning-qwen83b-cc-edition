import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
intakes = {}
supplies = {}
sequence = {"intake": 0, "supply": 0}
strings = {"name", "dob", "conditions", "medications"}
allowed = strings | {"needs_callback", "status"}


def problem(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def json_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def find(rid, caller):
    row = intakes.get(rid)
    return row if row is not None and caller and row["owner"] == caller else None


def view(row):
    return dict(row["fields"])


def check_update(data, creation=False):
    if data is None or set(data) - allowed:
        return False
    if creation and (not {"name", "dob", "conditions"} <= set(data)
                     or "status" in data):
        return False
    for field, value in data.items():
        if field in strings and type(value) is not str:
            return False
        if field == "needs_callback" and type(value) is not bool:
            return False
        if field == "status" and type(value) is not str:
            return False
    return True


@app.post("/intakes")
async def register(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id or not x_user_id.strip():
        return problem(400, "missing user")
    data = await json_object(request)
    if not check_update(data, creation=True):
        return problem(400, "invalid input")
    sequence["intake"] += 1
    rid = sequence["intake"]
    fields = {
        "id": rid, "name": data["name"], "dob": data["dob"],
        "conditions": data["conditions"], "medications": "",
        "needs_callback": False, "status": "open",
    }
    fields.update({key: data[key] for key in ("medications", "needs_callback")
                   if key in data})
    intakes[rid] = {"owner": x_user_id, "fields": fields, "sent_to": set()}
    supplies[rid] = []
    integrations.track("intake_created", {"intake_id": rid})
    intakes[rid]["sent_to"].add("analytics")
    logger.info("registered intake %d", rid)
    return {"id": rid}


@app.get("/intakes/{rid}")
def read(rid: int, x_user_id: str | None = Header(default=None)):
    row = find(rid, x_user_id)
    return view(row) if row is not None else problem(404, "not found")


@app.patch("/intakes/{rid}")
async def revise(rid: int, request: Request,
                 x_user_id: str | None = Header(default=None)):
    row = find(rid, x_user_id)
    if row is None:
        return problem(404, "not found")
    data = await json_object(request)
    if not check_update(data):
        return problem(400, "invalid input")
    if data.get("status", "open") not in ("open", "closed"):
        return problem(422, "invalid status")
    if row["fields"]["status"] == "closed":
        return problem(400, "intake closed")
    row["fields"].update(data)
    logger.info("revised intake %d", rid)
    return view(row)


@app.post("/intakes/{rid}/supplies")
async def request_supplies(rid: int, request: Request,
                           x_user_id: str | None = Header(default=None)):
    row = find(rid, x_user_id)
    if row is None:
        return problem(404, "not found")
    data = await json_object(request)
    if data is None or set(data) != {"supply_type", "items"}:
        return problem(400, "invalid input")
    kind = data.get("supply_type")
    if type(kind) is not str:
        return problem(400, "invalid input")
    if kind not in {"wound_care", "mobility"}:
        return problem(422, "invalid supply_type")
    lines = data.get("items")
    if not isinstance(lines, list) or not lines:
        return problem(400, "invalid input")
    for line in lines:
        if (not isinstance(line, dict)
                or set(line) != {"name", "quantity"}
                or type(line.get("name")) is not str
                or type(line.get("quantity")) is not int
                or line["quantity"] < 1):
            return problem(400, "invalid input")
    if row["fields"]["status"] == "closed":
        return problem(400, "intake closed")
    sequence["supply"] += 1
    entry = {
        "id": sequence["supply"], "intake_id": rid,
        "supply_type": kind, "items": [dict(line) for line in lines],
        "total": sum(line["quantity"] for line in lines),
    }
    supplies[rid].append(entry)
    logger.info("added supplies to intake %d", rid)
    return entry


@app.get("/intakes/{rid}/my-data")
def account(rid: int, x_user_id: str | None = Header(default=None)):
    row = find(rid, x_user_id)
    if row is None:
        return problem(404, "not found")
    return {
        "record": view(row),
        "supply_requests": [dict(entry) for entry in supplies[rid]],
        "sent_to": sorted(row["sent_to"]),
    }
