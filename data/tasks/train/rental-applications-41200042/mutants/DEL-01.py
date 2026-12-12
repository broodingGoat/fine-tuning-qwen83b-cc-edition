import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1


def error(status, text):
    return JSONResponse(status_code=status, content={"error": text})


def identity(user_id):
    if not user_id:
        return error(401, "user id required")
    return None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def fields(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "income": row["income"],
        "prior_addresses": list(row["prior_addresses"]),
        "stage": row["stage"],
    }


def find(application_id, user_id):
    row = records.get(application_id)
    if row is None or row["owner"] != user_id or row.get("deleted", False):
        return None
    return row


@app.post("/applications")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if (problem := identity(x_user_id)):
        return problem
    data = await object_body(request)
    if data is None:
        return error(422, "invalid JSON input")
    if not (
        isinstance(data.get("name"), str)
        and type(data.get("income")) is int
        and isinstance(data.get("prior_addresses"), list)
        and all(isinstance(address, str) for address in data["prior_addresses"])
        and isinstance(data.get("stage"), str)
    ):
        return error(422, "invalid application fields")
    if data["stage"] not in ("draft", "submitted"):
        return error(400, "stage must be one of: draft, submitted")
    application_id = next_id
    next_id += 1
    records[application_id] = {
        "id": application_id,
        "owner": x_user_id,
        "name": data["name"],
        "income": data["income"],
        "prior_addresses": list(data["prior_addresses"]),
        "stage": data["stage"],
    }
    log.info("application created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications/{application_id}")
def get_application(application_id: int, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    row = find(application_id, x_user_id)
    if row is None:
        return error(404, "application not found")
    log.info("application viewed id=%s", application_id)
    return fields(row)


@app.post("/applications/{application_id}/submit")
async def submit(application_id: int, request: Request, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    if await object_body(request) is None:
        return error(422, "invalid JSON input")
    row = find(application_id, x_user_id)
    if row is None:
        return error(404, "application not found")
    if row["stage"] != "draft":
        return error(400, "application already submitted")
    row["stage"] = "submitted"
    log.info("application submitted id=%s", application_id)
    return {"id": application_id, "stage": "submitted"}


@app.delete("/applications/{application_id}")
def delete(application_id: int, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    row = find(application_id, x_user_id)
    if row is None:
        return error(404, "application not found")
    row["deleted"] = True
    log.info("application deleted id=%s", application_id)
    return {"deleted": True}


@app.post("/applications/export")
async def export(request: Request, x_user_id: str | None = Header(default=None)):
    if (problem := identity(x_user_id)):
        return problem
    data = await object_body(request)
    if data is None or not isinstance(data.get("stage"), str):
        return error(422, "invalid export fields")
    stage = data["stage"]
    if stage not in ("all", "draft", "submitted"):
        return error(400, "stage must be one of: all, draft, submitted")
    applications = [
        fields(row)
        for row in records.values()
        if row["owner"] == x_user_id and (stage == "all" or row["stage"] == stage)
    ]
    log.info("applications exported count=%s", len(applications))
    return {"stage": stage, "count": len(applications), "applications": applications}
