import logging
import re

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")
people = {}
waitlist = []
sessions = []
export_rows = []
monthly_counts = {}
serial = 0
DETAIL_FIELDS = ("name", "dob", "email", "phone", "conditions", "medications")


def new_id():
    global serial
    serial += 1
    return serial


def error(status, message):
    return JSONResponse({"detail": message}, status_code=status)


def current(user):
    if not user:
        return None, error(400, "Missing user")
    record = people.get(user)
    if record is None:
        return None, error(404, "Not found")
    return record, None


async def object_body(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if type(value) is dict else None


def has_types(value, schema):
    if type(value) is not dict:
        return False
    for field, kind in schema.items():
        if field not in value or type(value[field]) is not kind:
            return False
        if kind is list and any(type(item) is not str for item in value[field]):
            return False
    return True


def valid_month(value):
    return type(value) is str and re.fullmatch(
        r"[0-9]{4}-(0[1-9]|1[0-2])", value
    ) is not None


def details(record):
    return {
        field: record[field][:] if type(record[field]) is list else record[field]
        for field in DETAIL_FIELDS
    }


@app.post("/me")
async def register(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "Missing user")
    data = await object_body(request)
    schema = dict.fromkeys(("name", "dob", "email", "phone", "stage"), str)
    schema.update(conditions=list, medications=list)
    if not has_types(data, schema):
        # A diagnostic message mistakenly includes the submitted questionnaire.
        return error(400, f"Invalid input: {data!r}")
    if data["stage"] not in ("draft", "ready"):
        return error(422, "invalid stage")
    if x_user_id in people:
        return error(400, "Intake already exists")
    key = new_id()
    people[x_user_id] = {**details(data), "intake_id": key, "stage": data["stage"]}
    logger.info("intake created")
    return JSONResponse({"intake_id": key}, status_code=201)


@app.get("/me")
def read_intake(x_user_id: str | None = Header(None)):
    record, failure = current(x_user_id)
    if failure is not None:
        return failure
    return dict(record)


@app.post("/me/waitlist")
async def join_waitlist(request: Request, x_user_id: str | None = Header(None)):
    record, failure = current(x_user_id)
    if failure is not None:
        return failure
    data = await object_body(request)
    if not has_types(data, {"priority": str}):
        return error(400, "Invalid input")
    if data["priority"] not in ("routine", "soon"):
        return error(422, "invalid priority")
    key = new_id()
    waitlist.append({
        "owner": x_user_id, "waitlist_id": key,
        "priority": data["priority"], **details(record),
    })
    logger.info("waitlist entry created")
    return JSONResponse({"waitlist_id": key}, status_code=201)


@app.post("/me/sessions")
async def add_session(request: Request, x_user_id: str | None = Header(None)):
    record, failure = current(x_user_id)
    if failure is not None:
        return failure
    data = await object_body(request)
    if not has_types(data, {"month": str, "status": str}):
        return error(400, "Invalid input")
    if data["status"] not in ("planned", "completed"):
        return error(422, "invalid status")
    if not valid_month(data["month"]):
        return error(400, "Invalid month")
    if data["status"] == "completed" and record["stage"] != "ready":
        return error(400, "Intake is not ready")

    key = new_id()
    sessions.append({
        "owner": x_user_id, "session_id": key,
        "month": data["month"], "status": data["status"], "name": record["name"],
    })
    if data["status"] == "completed":
        month = data["month"]
        monthly_counts[month] = monthly_counts.get(month, 0) + 1
        export_rows.append({
            "owner": x_user_id, "month": month,
            "session_id": key, **details(record),
        })
    logger.info("session created")
    return JSONResponse({"session_id": key}, status_code=201)


@app.delete("/me")
def delete_intake(x_user_id: str | None = Header(None)):
    record, failure = current(x_user_id)
    if failure is not None:
        return failure
    del people[x_user_id]
    waitlist[:] = [row for row in waitlist if row["owner"] != x_user_id]
    sessions[:] = [row for row in sessions if row["owner"] != x_user_id]
    export_rows[:] = [row for row in export_rows if row["owner"] != x_user_id]
    logger.info("intake deleted")
    return {"deleted": True}


@app.get("/admin/waitlist")
def list_waitlist():
    return {
        "entries": [
            {key: value for key, value in row.items() if key != "owner"}
            for row in waitlist
        ]
    }


@app.get("/admin/sessions")
def list_sessions():
    return {
        "sessions": [
            {key: value for key, value in row.items() if key != "owner"}
            for row in sessions
        ]
    }


@app.get("/admin/search")
def search(name: str | None = None):
    if name is None:
        return error(400, "Missing name")
    matches = []
    for source, rows in (
        ("intake", people.values()),
        ("waitlist", waitlist),
        ("export", export_rows),
    ):
        matches.extend(
            {"source": source, "name": row["name"], "dob": row["dob"]}
            for row in rows if name.casefold() in row["name"].casefold()
        )
    return {"matches": matches}


@app.get("/admin/export/monthly")
def monthly_export(month: str | None = None):
    if not valid_month(month):
        return error(400, "Invalid month")
    return {
        "month": month,
        "completed_sessions": monthly_counts.get(month, 0),
        "entries": [
            {
                key: value for key, value in row.items()
                if key not in ("owner", "month")
            }
            for row in export_rows if row["month"] == month
        ],
    }
