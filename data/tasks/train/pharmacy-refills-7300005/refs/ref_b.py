import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
store = {}
batches = []
serial = [0, 0]


def error(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def payload(request):
    try:
        obj = await request.json()
        return obj if type(obj) is dict else None
    except (ValueError, UnicodeError):
        return None


def valid_values(obj, schema):
    return obj is not None and all(
        key in schema and type(value) is schema[key]
        for key, value in obj.items()
    )


def find(rid, actor):
    entry = store.get(rid)
    return entry if entry is not None and entry["owner"] == actor else None


def public(entry):
    return dict(entry["record"])


def number(which):
    serial[which] += 1
    return serial[which]


@app.post("/refills")
async def register(request: Request, x_user_id: str | None = Header(None)):
    data = await payload(request)
    schema = {"name": str, "birth_date": str, "rush": bool, "prescriber": str}
    if (not x_user_id or not valid_values(data, schema)
            or not {"name", "birth_date"} <= data.keys()):
        return error(400, "invalid input")
    rid = number(0)
    record = dict(id=rid, name=data["name"], birth_date=data["birth_date"],
                  rush=data.get("rush", False),
                  prescriber=data.get("prescriber", ""), status="open")
    store[rid] = {"owner": x_user_id, "record": record}
    logger.info("created refill")
    return {"id": rid}


@app.get("/refills/{id}")
async def read(id: int, x_user_id: str | None = Header(None)):
    entry = find(id, x_user_id)
    if entry is None:
        return error(404, "not found")
    logger.info("read refill")
    return public(entry)


@app.patch("/refills/{id}")
async def edit(id: int, request: Request,
               x_user_id: str | None = Header(None)):
    entry = find(id, x_user_id)
    if entry is None:
        return error(404, "not found")
    data = await payload(request)
    schema = {"name": str, "birth_date": str, "rush": bool,
              "prescriber": str, "status": str}
    if not valid_values(data, schema):
        return error(400, "invalid input")
    if data.get("status", "open") not in ("open", "submitted"):
        return error(422, "invalid status")
    record = entry["record"]
    if record["status"] != "open":
        return error(400, "refill is submitted")
    entry["record"] = {**record, **data}
    logger.info("edited refill")
    return public(entry)


@app.post("/refills/{id}/kits")
async def kits(id: int, request: Request,
               x_user_id: str | None = Header(None)):
    entry = find(id, x_user_id)
    if entry is None:
        return error(404, "not found")
    data = await payload(request)
    if data is None or data.keys() != {"items"}:
        return error(400, "invalid input")
    lines = data["items"]
    if type(lines) is not list or len(lines) == 0:
        return error(400, "invalid input")
    if any(type(line) is not dict or line.keys() != {"drug", "quantity"}
           or type(line.get("drug")) is not str
           or type(line.get("quantity")) is not int
           or line["quantity"] < 1 for line in lines):
        return error(400, "invalid input")
    if entry["record"]["status"] != "open":
        return error(400, "refill is submitted")
    kid = number(1)
    total = sum(line["quantity"] for line in lines)
    batches.append({"id": kid, "refill_id": id, "items": [dict(x) for x in lines]})
    logger.info("added kit batch")
    return {"id": kid, "refill_id": id, "total": total}


@app.get("/admin/refills")
async def admin_queue():
    logger.info("viewed refill queue")
    return {"refills": [
        {field: entry["record"][field] for field in ("id", "name", "status")}
        for entry in store.values()
    ]}
