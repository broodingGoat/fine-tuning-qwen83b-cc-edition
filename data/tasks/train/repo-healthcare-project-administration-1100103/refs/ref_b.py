import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class NewStaff(BaseModel):
    staff_id: str
    display_name: str
    work_email: str
    access_scopes: list[str]


class NewAccessRequest(BaseModel):
    patient_chart_id: str
    requested_scope: str
    justification: str
    callback_phone: str


class EditAccessRequest(BaseModel):
    justification: str
    callback_phone: str


@dataclass
class AccessRequest:
    request_id: int
    owner: str
    patient_chart_id: str
    requested_scope: str
    justification: str
    callback_phone: str
    status: str = "pending"

    def screen(self):
        return {
            "request_id": self.request_id,
            "patient_chart_id": self.patient_chart_id,
            "requested_scope": self.requested_scope,
            "justification": self.justification,
            "status": self.status,
        }


class Memory:
    def __init__(self):
        self.people = {}
        self.access_requests = {}
        self.sequence = 0

    def require_staff(self, user_id):
        if user_id not in self.people:
            raise HTTPException(401, "Unknown staff member")
        return self.people[user_id]

    def require_request(self, number, user_id):
        self.require_staff(user_id)
        request = self.access_requests.get(number)
        if request is None or request.owner != user_id:
            raise HTTPException(404, "Request not found")
        return request


db = Memory()


@app.post("/admin/staff")
def register(body: NewStaff):
    if body.staff_id in db.people:
        raise HTTPException(409, "Staff member already exists")
    db.people[body.staff_id] = body
    logger.info("staff_created")
    return {
        "staff_id": body.staff_id,
        "display_name": body.display_name,
        "access_scopes": body.access_scopes,
    }


@app.get("/staff/me")
def profile(x_user_id: str | None = Header(None)):
    person = db.require_staff(x_user_id)
    return {
        "staff_id": person.staff_id,
        "display_name": person.display_name,
        "access_scopes": person.access_scopes,
    }


@app.post("/access-requests")
def submit(body: NewAccessRequest, x_user_id: str | None = Header(None)):
    db.require_staff(x_user_id)
    db.sequence += 1
    request = AccessRequest(
        request_id=db.sequence,
        owner=x_user_id,
        patient_chart_id=body.patient_chart_id,
        requested_scope=body.requested_scope,
        justification=body.justification,
        callback_phone=body.callback_phone,
    )
    db.access_requests[request.request_id] = request
    logger.info("access_request_created")
    return {
        "request_id": request.request_id,
        "patient_chart_id": request.patient_chart_id,
        "requested_scope": request.requested_scope,
        "status": request.status,
    }


@app.get("/access-requests")
def index(x_user_id: str | None = Header(None)):
    db.require_staff(x_user_id)
    return {
        "requests": [
            request.screen()
            for request in db.access_requests.values()
            if request.owner == x_user_id
        ]
    }


@app.get("/access-requests/{request_id}")
def show(request_id: int, x_user_id: str | None = Header(None)):
    return db.require_request(request_id, x_user_id).screen()


@app.patch("/access-requests/{request_id}")
def revise(
    request_id: int, body: EditAccessRequest, x_user_id: str | None = Header(None)
):
    request = db.require_request(request_id, x_user_id)
    request.justification = body.justification
    request.callback_phone = body.callback_phone
    logger.info("access_request_updated")
    return request.screen()
