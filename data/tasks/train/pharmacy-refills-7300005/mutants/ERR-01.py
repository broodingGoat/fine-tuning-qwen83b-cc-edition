import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
owners = {}
kits = {}
next_refill = 1
next_kit = 1
FIELDS = {"name": str, "birth_date": str, "rush": bool,
          "prescriber": str, "status": str}


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def owner_record(rid, user):
    record = records.get(rid)
    if record is None or owners.get(rid) != user:
        return None
    return record


def check_fields(data, allowed):
    if any(key not in allowed or type(value) is not allowed[key]
           for key, value in data.items()):
        return fail(400, "invalid input")
    if "status" in data and data["status"] not in ("open", "submitted"):
        return fail(422, "invalid status")
    return None


@app.post("/refills")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_refill
    if not x_user_id:
        return fail(400, "invalid input")
    data = await body_object(request)
    if data is None or "name" not in data or "birth_date" not in data:
        return fail(400, "invalid input")
    issue = check_fields(data, {key: FIELDS[key] for key in
                                ("name", "birth_date", "rush", "prescriber")})
    if issue:
        return issue
    rid = next_refill
    next_refill += 1
    records[rid] = {"id": rid, "name": data["name"],
                    "birth_date": data["birth_date"],
                    "rush": data.get("rush", False),
                    "prescriber": data.get("prescriber", ""),
                    "status": "open"}
    owners[rid] = x_user_id
    log.info("refill created")
    return {"id": rid}


@app.get("/refills/{id}")
async def detail(id: int, x_user_id: str | None = Header(default=None)):
    record = owner_record(id, x_user_id)
    if record is None:
        return fail(404, f"refill {id} not found")
    log.info("refill viewed")
    return record.copy()


@app.patch("/refills/{id}")
async def change(id: int, request: Request,
                 x_user_id: str | None = Header(default=None)):
    record = owner_record(id, x_user_id)
    if record is None:
        return fail(404, f"refill {id} not found")
    data = await body_object(request)
    if data is None:
        return fail(400, "invalid input")
    issue = check_fields(data, FIELDS)
    if issue:
        return issue
    if record["status"] == "submitted":
        return fail(400, "refill is submitted")
    record.update(data)
    log.info("refill updated")
    return record.copy()


@app.post("/refills/{id}/kits")
async def add_kits(id: int, request: Request,
                   x_user_id: str | None = Header(default=None)):
    global next_kit
    record = owner_record(id, x_user_id)
    if record is None:
        return fail(404, f"refill {id} not found")
    data = await body_object(request)
    if data is None or set(data) != {"items"}:
        return fail(400, "invalid input")
    items = data["items"]
    if not isinstance(items, list) or not items:
        return fail(400, "invalid input")
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"drug", "quantity"}
                or type(item["drug"]) is not str
                or type(item["quantity"]) is not int
                or item["quantity"] <= 0):
            return fail(400, "invalid input")
    if record["status"] == "submitted":
        return fail(400, "refill is submitted")
    kid = next_kit
    next_kit += 1
    result = {"id": kid, "refill_id": id,
              "total": sum(item["quantity"] for item in items)}
    kits[kid] = {"refill_id": id, "items": [item.copy() for item in items],
                 "total": result["total"]}
    log.info("sample kits added")
    return result


@app.get("/admin/refills")
async def queue():
    log.info("refill queue viewed")
    return {"refills": [{"id": record["id"], "name": record["name"],
                         "status": record["status"]}
                        for record in records.values()]}
