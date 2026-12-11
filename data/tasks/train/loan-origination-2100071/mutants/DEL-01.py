import logging
import time

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
rows = {}
next_id = 1


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def owned(application_id, user):
    row = rows.get(application_id)
    if row is None or row.get("deleted") or not user or row["owner"] != user:
        return None
    return row


def public(row):
    return {key: row[key] for key in (
        "id", "name", "tax_id", "bank_statements", "credit_score", "stage"
    )}


@app.post("/applications")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    data = await body(request)
    if not x_user_id or data is None or not (
        isinstance(data.get("name"), str)
        and isinstance(data.get("tax_id"), str)
        and isinstance(data.get("bank_statements"), list)
        and all(isinstance(s, str) for s in data["bank_statements"])
        and type(data.get("credit_score")) is int
    ):
        return error(400, "invalid input")
    application_id = next_id
    next_id += 1
    rows[application_id] = {
        "id": application_id,
        "owner": x_user_id,
        "name": data["name"],
        "tax_id": data["tax_id"],
        "bank_statements": data["bank_statements"][:],
        "credit_score": data["credit_score"],
        "stage": "draft",
        "created": time.time(),
        "deleted": False,
    }
    logger.info("application created id=%s", application_id)
    return JSONResponse({"id": application_id}, status_code=201)


@app.get("/applications/{application_id}")
async def view(application_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(application_id, x_user_id)
    if row is None:
        return error(404, "not found")
    logger.info("application viewed id=%s", application_id)
    return public(row)


@app.put("/applications/{application_id}/stage")
async def change_stage(
    application_id: int, request: Request, x_user_id: str | None = Header(default=None)
):
    row = owned(application_id, x_user_id)
    if row is None:
        return error(404, "not found")
    data = await body(request)
    if data is None or not isinstance(data.get("stage"), str):
        return error(400, "invalid input")
    if data["stage"] not in ("draft", "submitted"):
        return error(422, "invalid stage")
    if row["stage"] == "submitted":
        return error(409, "application already submitted")
    row["stage"] = data["stage"]
    logger.info("application stage changed id=%s", application_id)
    return {"id": application_id, "stage": row["stage"]}


@app.delete("/applications/{application_id}")
async def delete(application_id: int, x_user_id: str | None = Header(default=None)):
    row = owned(application_id, x_user_id)
    if row is None:
        return error(404, "not found")
    row["deleted"] = True
    logger.info("application deleted id=%s", application_id)
    return Response(status_code=204)


@app.get("/admin/retention/inventory")
async def inventory():
    logger.info("retention inventory requested")
    return {"applications": [public(row) for row in rows.values()]}


@app.post("/admin/retention/run")
async def retention(request: Request):
    data = await body(request)
    if data is None or type(data.get("older_than_days")) is not int:
        return error(400, "invalid input")
    days = data["older_than_days"]
    if days < 0:
        return error(400, "invalid interval")
    cutoff = time.time() - days * 86400
    removed = [
        application_id for application_id, row in rows.items()
        if not row["deleted"]
        and row["stage"] == "submitted"
        and row["created"] <= cutoff
    ]
    for application_id in removed:
        rows[application_id]["deleted"] = True
    logger.info("retention run removed=%s", len(removed))
    return {"removed_ids": removed}
