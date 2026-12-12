import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
by_user = {}
parts = []
next_export = 1
next_part = 1


def problem(code, text):
    return JSONResponse({"detail": text}, status_code=code)


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    return body if type(body) is dict else None


def user_and_record(request, export_id):
    user = request.headers.get("X-User-Id")
    record = by_user.get(user, {}).get(export_id) if user else None
    return user, record


def fields_ok(body, required=()):
    if body is None or any(name not in body for name in required):
        return False
    for name in ("employee_id", "tax_id"):
        if name in body and (type(body[name]) is not str or
                             (name == "employee_id" and not body[name])):
            return False
    if "salary" in body and (type(body["salary"]) is not int or body["salary"] < 0):
        return False
    if "approved" in body and type(body["approved"]) is not bool:
        return False
    if "state" in body and type(body["state"]) is not str:
        return False
    return True


def entries_ok(items):
    if type(items) is not list or len(items) == 0:
        return False
    for item in items:
        if type(item) is not dict:
            return False
        if type(item.get("part_code")) is not str or not item["part_code"]:
            return False
        if type(item.get("quantity")) is not int or item["quantity"] <= 0:
            return False
    return True


@app.post("/exports")
async def create(request: Request):
    global next_export
    user = request.headers.get("X-User-Id")
    if not user:
        return problem(400, "missing header")
    body = await object_body(request)
    if not fields_ok(body, ("employee_id", "salary")):
        return problem(400, "invalid input")
    number = next_export
    next_export += 1
    record = dict(id=number, employee_id=body["employee_id"],
                  salary=body["salary"], approved=body.get("approved", False),
                  tax_id=body.get("tax_id", ""), state="draft")
    by_user.setdefault(user, {})[number] = record
    logger.info("created export %s", number)
    return JSONResponse({"id": number}, status_code=201)


@app.get("/exports")
async def summaries(request: Request):
    user = request.headers.get("X-User-Id")
    if not user:
        return problem(400, "missing header")
    result = []
    for record in by_user.get(user, {}).values():
        result.append({name: record[name] for name in ("id", "employee_id", "state")})
    logger.info("listed exports")
    return {"exports": result}


@app.get("/exports/{export_id}")
async def detail(export_id: int, request: Request):
    user, record = user_and_record(request, export_id)
    if not user:
        return problem(400, "missing header")
    if record is None:
        return problem(404, "export not found")
    logger.info("read export %s", export_id)
    return record.copy()


@app.patch("/exports/{export_id}")
async def change(export_id: int, request: Request):
    user, record = user_and_record(request, export_id)
    if not user:
        return problem(400, "missing header")
    if record is None:
        return problem(404, "export not found")
    body = await object_body(request)
    if not fields_ok(body):
        return problem(400, "invalid input")
    if "state" in body and body["state"] not in {"draft", "final"}:
        return problem(422, "invalid state")
    changes = {key: value for key, value in body.items()
               if key in {"employee_id", "salary", "approved", "tax_id", "state"}}
    record.update(changes)
    logger.info("changed export %s", export_id)
    return record.copy()


@app.post("/exports/{export_id}/parts-requests")
async def add_parts(export_id: int, request: Request):
    global next_part
    user, record = user_and_record(request, export_id)
    if not user:
        return problem(400, "missing header")
    if record is None:
        return problem(404, "export not found")
    body = await object_body(request)
    items = body.get("items") if body is not None else None
    if not entries_ok(items):
        return problem(400, "invalid input")
    if record["state"] == "final":
        return problem(409, "export is final")
    result = {"id": next_part, "export_id": export_id,
              "total": sum(line["quantity"] for line in items)}
    next_part += 1
    parts.append({**result, "items": [line.copy() for line in items]})
    logger.info("created parts request %s", result["id"])
    return JSONResponse(result, status_code=201)
