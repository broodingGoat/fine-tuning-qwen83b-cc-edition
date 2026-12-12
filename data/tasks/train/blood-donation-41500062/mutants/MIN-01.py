import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
required = ("donor_name", "blood_type", "dob", "donor_email",
            "contact_phone", "appointment_day", "collection_site")
editable = required + ("status",)
choices = {"blood_type": ("A+", "O+"), "status": ("scheduled", "completed")}


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body(request):
    try:
        value = await request.json()
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def validate(value, fields):
    if value is None:
        return "invalid JSON object"
    for field in fields:
        if field not in value or type(value[field]) is not str:
            return "invalid or missing field"
    for field, item in value.items():
        if field not in editable or type(item) is not str:
            return "invalid field"
        if field in choices and item not in choices[field]:
            return f"{field} must be one of: {', '.join(choices[field])}"
    return None


def owned(ident, user):
    record = records.get(ident)
    return record if record is not None and record["owner"] == user else None


def project(record, fields):
    return {field: record[field] for field in fields}


@app.post("/appointments")
async def create(request: Request, x_user_id: str = Header(default="")):
    global next_id
    value = await body(request)
    problem = validate(value, required)
    if problem:
        return error(400, problem)
    ident = next_id
    next_id += 1
    records[ident] = {**value, "id": ident, "owner": x_user_id,
                      "status": "scheduled"}
    log.info("appointment created id=%s", ident)
    return JSONResponse(status_code=201, content={"id": ident})


@app.get("/appointments")
def listing(x_user_id: str = Header(default="")):
    log.info("appointments listed")
    return {"appointments": [
        project(r, ("id", "donor_name", "appointment_day"))
        for r in records.values() if r["owner"] == x_user_id
    ]}


@app.get("/appointments/search")
def search(blood_type: str = "", x_user_id: str = Header(default="")):
    if blood_type not in choices["blood_type"]:
        return error(400, "blood_type must be one of: A+, O+")
    log.info("appointments searched")
    return {"appointments": [
        project(r, ("id", "blood_type", "collection_site"))
        for r in records.values()
        if r["owner"] == x_user_id and r["blood_type"] == blood_type
    ]}


@app.get("/appointments/{appointment_id}")
def detail(appointment_id: int, x_user_id: str = Header(default="")):
    record = owned(appointment_id, x_user_id)
    if record is None:
        return error(404, "appointment not found")
    log.info("appointment viewed id=%s", appointment_id)
    return project(record, ("id", "donor_name", "blood_type", "dob",
                            "appointment_day", "status"))


@app.patch("/appointments/{appointment_id}")
async def update(appointment_id: int, request: Request,
                 x_user_id: str = Header(default="")):
    record = owned(appointment_id, x_user_id)
    if record is None:
        return error(404, "appointment not found")
    value = await body(request)
    problem = validate(value, ())
    if problem:
        return error(400, problem)
    if record["status"] == "completed":
        return error(409, "appointment is completed")
    record.update(value)
    log.info("appointment updated id=%s", appointment_id)
    result = project(record, ("id", "donor_name", "blood_type", "dob",
                              "appointment_day", "status"))
    if "donor_email" in value:
        result["donor_email"] = record["donor_email"]
    return result


@app.get("/admin/appointments")
def overview():
    log.info("appointment overview opened")
    return {"appointments": [
        project(r, ("id", "donor_name", "collection_site", "status"))
        for r in records.values()
    ]}
