import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
FIELDS = {
    "household_size": int, "monthly_income": int,
    "address": str, "reminder_phone": str,
}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request, include_stage=False):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    required = {**FIELDS, **({"stage": str} if include_stage else {})}
    if any(
        name not in value or type(value[name]) is not kind
        for name, kind in required.items()
    ):
        return None
    return {name: value[name] for name in required}


def owned(rid, owner):
    row = records.get(rid)
    return (
        row if row is not None
        and not row["deleted"]
        and row["owner_id"] == owner
        else None
    )


def view(row):
    return {key: row[key] for key in ("id", *FIELDS, "stage")}


@app.post("/registrations")
async def create(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "invalid request")
    values = await body(request)
    if values is None:
        return error(400, "invalid request")
    global next_id
    rid = next_id
    next_id += 1
    records[rid] = {
        "id": rid, "owner_id": x_user_id, **values,
        "stage": "active", "sent_to": [], "deleted": False,
    }
    integrations.send_sms(values["reminder_phone"], "Registration received")
    records[rid]["sent_to"].append("sms")
    integrations.track("registry_created", {"record_id": rid})
    records[rid]["sent_to"].append("analytics")
    log.info("registration created")
    return {"id": rid}


@app.get("/registrations/{rid}")
def get(rid: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "invalid request")
    row = owned(rid, x_user_id)
    return view(row) if row is not None else error(404, "not found")


@app.put("/registrations/{rid}")
async def update(rid: int, request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "invalid request")
    row = owned(rid, x_user_id)
    if row is None:
        return error(404, "not found")
    values = await body(request, True)
    if values is None:
        return error(400, "invalid request")
    if values["stage"] not in ("active", "paused"):
        return error(400, "stage must be one of: active, paused")
    if row["stage"] == "paused":
        return error(409, "registration is paused")
    row.update(values)
    log.info("registration updated")
    return view(row)


@app.delete("/registrations/{rid}")
def delete(rid: int, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "invalid request")
    row = owned(rid, x_user_id)
    if row is None:
        return error(404, "not found")
    row["deleted"] = True
    log.info("registration deleted")
    return {"deleted": True}


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(None)):
    if not x_user_id:
        return error(400, "invalid request")
    return {
        "records": [
            {key: value for key, value in row.items() if key != "deleted"}
            for row in records.values()
            if row["owner_id"] == x_user_id
        ]
    }
