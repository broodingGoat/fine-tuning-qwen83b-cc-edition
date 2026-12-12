import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
audit = logging.getLogger("app")


class ApplicationError(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message


@app.exception_handler(ApplicationError)
async def application_error_handler(request, exc):
    return JSONResponse(
        status_code=exc.code, content={"error": exc.message}
    )


class ApplicationStore:
    def __init__(self):
        self.rows = {}
        self.sequence = 0

    def insert(self, owner, values):
        self.sequence += 1
        number = self.sequence
        self.rows[number] = dict(
            id=number,
            owner=owner,
            name=values["name"],
            career_goals=values["career_goals"],
            email=values["email"],
            stage=values["stage"],
            status="draft",
        )
        return number

    def owned(self, number, owner):
        item = self.rows.get(number)
        if item is None or item["owner"] != owner:
            raise ApplicationError(404, "Application not found")
        return item


store = ApplicationStore()


def identity(request):
    value = request.headers.get("X-User-Id")
    if not value:
        raise ApplicationError(400, "X-User-Id is required")
    return value


async def incoming(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeError):
        raise ApplicationError(400, "Invalid JSON object")
    if not isinstance(data, dict):
        raise ApplicationError(400, "Invalid JSON object")
    return data


def require_strings(data, names):
    for name in names:
        if name not in data or not isinstance(data[name], str):
            raise ApplicationError(400, "Invalid application fields")


def require_stage(value):
    if value not in ("exploring", "ready"):
        raise ApplicationError(400, "stage must be one of: exploring, ready")


def projection(item, keys):
    return {key: item[key] for key in keys}


@app.post("/applications")
async def register(request: Request):
    owner = identity(request)
    values = await incoming(request)
    require_strings(values, ("name", "career_goals", "email", "stage"))
    require_stage(values["stage"])
    number = store.insert(owner, values)
    audit.info("application created id=%d", number)
    return JSONResponse(status_code=201, content={"id": number})


@app.get("/applications/{application_id}")
async def inspect(application_id: int, request: Request):
    row = store.owned(application_id, identity(request))
    return projection(
        row, ("id", "name", "career_goals", "email", "stage", "status")
    )


@app.put("/applications/{application_id}")
async def revise(application_id: int, request: Request):
    row = store.owned(application_id, identity(request))
    values = await incoming(request)
    require_strings(values, ("career_goals", "stage"))
    require_stage(values["stage"])
    if row["status"] != "draft":
        raise ApplicationError(409, "Application already submitted")
    row.update(career_goals=values["career_goals"], stage=values["stage"])
    return projection(row, ("id", "career_goals", "stage", "status"))


@app.post("/applications/{application_id}/submit")
async def finish(application_id: int, request: Request):
    row = store.owned(application_id, identity(request))
    await incoming(request)
    if row["status"] != "draft":
        raise ApplicationError(409, "Application already submitted")
    row["status"] = "submitted"
    audit.info("application submitted id=%d", application_id)
    return projection(row, ("id", "status"))
