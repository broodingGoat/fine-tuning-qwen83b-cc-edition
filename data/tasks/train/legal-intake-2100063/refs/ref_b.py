import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from integrations import track


app = FastAPI()
logger = logging.getLogger("app")
cases_by_user = {}
exports_by_user = {}
metric_choices = {}
counters = {"intake": 0, "export": 0}
allowed_types = ("family", "employment", "litigation")
public_fields = (
    "id", "name", "case_type", "case_details", "contact_email",
    "contact_phone", "status",
)


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def read_map(request):
    try:
        body = await request.json()
        if type(body) is dict:
            return body
    except (ValueError, UnicodeDecodeError):
        pass
    return None


def new_id(kind):
    counters[kind] += 1
    return counters[kind]


def owned(bucket, user, identifier):
    return bucket.get(user or "", {}).get(identifier)


@app.post("/intakes")
async def add(request: Request, x_user_id: str | None = Header(None)):
    body = await read_map(request)
    required = ("name", "case_type", "case_details", "contact_email", "contact_phone")
    if not x_user_id or body is None or not all(type(body.get(k)) is str for k in required):
        return failure(400, "invalid input")
    if body["case_type"] not in allowed_types:
        return failure(422, "invalid case_type")
    identifier = new_id("intake")
    entry = {key: body[key] for key in required}
    entry.update(id=identifier, status="draft")
    cases_by_user.setdefault(x_user_id, {})[identifier] = entry
    logger.info("created intake %d", identifier)
    return {"id": identifier}


@app.post("/intakes/{id}/submit")
async def submit(id: int, request: Request, x_user_id: str | None = Header(None)):
    if await read_map(request) is None:
        return failure(400, "invalid input")
    entry = owned(cases_by_user, x_user_id, id)
    if entry is None:
        return failure(404, "not found")
    if entry["status"] != "draft":
        return failure(409, "already submitted")
    entry["status"] = "submitted"
    logger.info("submitted intake %d", id)
    return {"id": id, "status": "submitted"}


@app.post("/exports")
async def export(request: Request, x_user_id: str | None = Header(None)):
    body = await read_map(request)
    identifiers = None if body is None else body.get("intake_ids")
    if (not x_user_id or type(identifiers) is not list or not identifiers
            or any(type(i) is not int for i in identifiers)):
        return failure(400, "invalid input")
    entries = []
    for identifier in identifiers:
        entry = owned(cases_by_user, x_user_id, identifier)
        if entry is None:
            return failure(404, "not found")
        entries.append(entry)
    if any(entry["status"] != "submitted" for entry in entries):
        return failure(409, "intake not submitted")
    identifier = new_id("export")
    result = {
        "export_id": identifier,
        "rows": [{field: entry[field] for field in public_fields} for entry in entries],
    }
    exports_by_user.setdefault(x_user_id, {})[identifier] = result
    logger.info("created export %d", identifier)
    if metric_choices.get(x_user_id) is True:
        track("intakes_exported", {"count": len(identifiers)})
    return result


@app.get("/exports/{id}")
async def retrieve(id: int, x_user_id: str | None = Header(None)):
    result = owned(exports_by_user, x_user_id, id)
    if result is None:
        return failure(404, "not found")
    logger.info("retrieved export %d", id)
    return result


@app.get("/preferences/export_metrics")
async def preference(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(400, "invalid input")
    return {"enabled": metric_choices.get(x_user_id, False)}


@app.put("/preferences/export_metrics")
async def change_preference(request: Request, x_user_id: str | None = Header(None)):
    body = await read_map(request)
    if not x_user_id or body is None or type(body.get("enabled")) is not bool:
        return failure(400, "invalid input")
    metric_choices[x_user_id] = body["enabled"]
    logger.info("changed export metrics preference")
    return {"enabled": metric_choices[x_user_id]}
