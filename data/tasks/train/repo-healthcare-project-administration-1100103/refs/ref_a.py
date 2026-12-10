import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
staff = {}
requests = {}
next_id = 1


class StaffInput(BaseModel):
    staff_id: str
    display_name: str
    work_email: str
    access_scopes: list[str]


class RequestInput(BaseModel):
    patient_chart_id: str
    requested_scope: str
    justification: str
    callback_phone: str


class RequestUpdate(BaseModel):
    justification: str
    callback_phone: str


def caller(x_user_id):
    if not x_user_id or x_user_id not in staff:
        raise HTTPException(status_code=401, detail="Unknown staff member")
    return x_user_id


def detail(row):
    return {
        key: row[key]
        for key in (
            "request_id",
            "patient_chart_id",
            "requested_scope",
            "justification",
            "status",
        )
    }


def owned(request_id, staff_id):
    row = requests.get(request_id)
    if row is None or row["staff_id"] != staff_id:
        raise HTTPException(status_code=404, detail="Request not found")
    return row


@app.post("/admin/staff")
def add_staff(data: StaffInput):
    if data.staff_id in staff:
        raise HTTPException(status_code=409, detail="Staff member already exists")
    staff[data.staff_id] = data.model_dump()
    log.info("staff_created")
    return {
        "staff_id": data.staff_id,
        "display_name": data.display_name,
        "access_scopes": data.access_scopes,
    }


@app.get("/staff/me")
def get_me(x_user_id: str | None = Header(default=None)):
    row = staff[caller(x_user_id)]
    return {
        "staff_id": row["staff_id"],
        "display_name": row["display_name"],
        "access_scopes": row["access_scopes"],
    }


@app.post("/access-requests")
def add_request(data: RequestInput, x_user_id: str | None = Header(default=None)):
    global next_id
    staff_id = caller(x_user_id)
    row = {
        **data.model_dump(),
        "request_id": next_id,
        "staff_id": staff_id,
        "status": "pending",
    }
    requests[next_id] = row
    next_id += 1
    log.info("access_request_created")
    return {
        key: row[key]
        for key in ("request_id", "patient_chart_id", "requested_scope", "status")
    }


@app.get("/access-requests")
def list_requests(x_user_id: str | None = Header(default=None)):
    staff_id = caller(x_user_id)
    return {"requests": [detail(r) for r in requests.values() if r["staff_id"] == staff_id]}


@app.get("/access-requests/{request_id}")
def get_request(request_id: int, x_user_id: str | None = Header(default=None)):
    return detail(owned(request_id, caller(x_user_id)))


@app.patch("/access-requests/{request_id}")
def update_request(
    request_id: int, data: RequestUpdate, x_user_id: str | None = Header(default=None)
):
    row = owned(request_id, caller(x_user_id))
    row["justification"] = data.justification
    row["callback_phone"] = data.callback_phone
    log.info("access_request_updated")
    return detail(row)
