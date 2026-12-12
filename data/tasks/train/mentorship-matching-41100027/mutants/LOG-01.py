import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
applications = {}
next_id = 1
STAGES = ("exploring", "ready")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id") or None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    return body if isinstance(body, dict) else None


def text_fields(body, fields):
    if body is None:
        return False
    return all(field in body and isinstance(body[field], str) for field in fields)


def find(application_id, user_id):
    row = applications.get(application_id)
    return row if row is not None and row["owner"] == user_id else None


def invalid_stage(body):
    if body["stage"] not in STAGES:
        return error(400, "stage must be one of: exploring, ready")
    return None


@app.post("/applications")
async def create_application(request: Request):
    global next_id
    user_id = caller(request)
    if user_id is None:
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if not text_fields(body, ("name", "career_goals", "email", "stage")):
        return error(400, "Invalid application fields")
    stage_error = invalid_stage(body)
    if stage_error is not None:
        return stage_error

    application_id = next_id
    next_id += 1
    applications[application_id] = {
        "id": application_id,
        "owner": user_id,
        "name": body["name"],
        "career_goals": body["career_goals"],
        "email": body["email"],
        "stage": body["stage"],
        "status": "draft",
    }
    logger.info("application created id=%s request=%s", application_id, body)
    return JSONResponse(status_code=201, content={"id": application_id})


@app.get("/applications/{application_id}")
async def get_application(application_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "X-User-Id is required")
    row = find(application_id, user_id)
    if row is None:
        return error(404, "Application not found")
    return {
        key: row[key]
        for key in ("id", "name", "career_goals", "email", "stage", "status")
    }


@app.put("/applications/{application_id}")
async def update_application(application_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "X-User-Id is required")
    row = find(application_id, user_id)
    if row is None:
        return error(404, "Application not found")
    body = await object_body(request)
    if not text_fields(body, ("career_goals", "stage")):
        return error(400, "Invalid application fields")
    stage_error = invalid_stage(body)
    if stage_error is not None:
        return stage_error
    if row["status"] == "submitted":
        return error(409, "Application already submitted")
    row["career_goals"] = body["career_goals"]
    row["stage"] = body["stage"]
    return {
        key: row[key] for key in ("id", "career_goals", "stage", "status")
    }


@app.post("/applications/{application_id}/submit")
async def submit_application(application_id: int, request: Request):
    user_id = caller(request)
    if user_id is None:
        return error(400, "X-User-Id is required")
    row = find(application_id, user_id)
    if row is None:
        return error(404, "Application not found")
    if await object_body(request) is None:
        return error(400, "Invalid JSON object")
    if row["status"] == "submitted":
        return error(409, "Application already submitted")
    row["status"] = "submitted"
    logger.info("application submitted id=%s", application_id)
    return {"id": application_id, "status": "submitted"}
