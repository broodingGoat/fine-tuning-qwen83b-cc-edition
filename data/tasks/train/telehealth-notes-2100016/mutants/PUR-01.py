import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


app = FastAPI()
logger = logging.getLogger("app")
batches = {}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


def owned(batch_id, user):
    record = batches.get(batch_id)
    return record if record is not None and record["owner"] == user else None


@app.post("/imports")
async def create_import(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    body = await object_body(request)
    if body is None:
        return error(400, "invalid request")
    source = body.get("source")
    if not isinstance(source, str):
        return error(400, "invalid request")
    if source not in ("csv", "portal"):
        return error(400, "source must be one of: csv, portal")
    entries = body.get("entries")
    if not isinstance(entries, list) or not entries:
        return error(400, "invalid request")
    if any(
        not isinstance(item, dict)
        or not isinstance(item.get("patient_name"), str)
        or not isinstance(item.get("diagnosis"), str)
        for item in entries
    ):
        return error(400, "invalid request")
    batch_id = uuid4().hex
    batches[batch_id] = {
        "owner": user,
        "source": source,
        "status": "open",
        "entries": [
            {"patient_name": item["patient_name"], "diagnosis": item["diagnosis"]}
            for item in entries
        ],
    }
    logger.info("import created")
    return {"batch_id": batch_id}


@app.get("/imports/{batch_id}")
async def view_import(batch_id: str, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    record = owned(batch_id, user)
    if record is None:
        return error(404, "batch not found")
    logger.info("import viewed")
    return {
        "batch_id": batch_id,
        "source": record["source"],
        "status": record["status"],
        "entries": record["entries"],
    }


@app.post("/imports/{batch_id}/complete")
async def complete_import(batch_id: str, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "invalid request")
    if await object_body(request) is None:
        return error(400, "invalid request")
    record = owned(batch_id, user)
    if record is None:
        return error(404, "batch not found")
    if record["status"] == "complete":
        return error(409, "batch already complete")
    record["status"] = "complete"
    count = len(record["entries"])
    integrations.track(
        "visit_notes_import_completed",
        {
            "batch_id": batch_id,
            "entry_count": count,
            "imported_notes": record["entries"],
        },
    )
    logger.info("import completed")
    return {"batch_id": batch_id, "status": "complete", "entry_count": count}
