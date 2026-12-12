import logging
from dataclasses import dataclass

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class RentalFile:
    identifier: int
    owner: str
    name: str
    income: int
    prior_addresses: list[str]
    home_address: str
    signup_day: str
    status: str = "draft"

    def display(self):
        return {
            "id": self.identifier,
            "name": self.name,
            "income": self.income,
            "prior_addresses": self.prior_addresses,
            "home_address": self.home_address,
            "signup_day": self.signup_day,
            "status": self.status,
        }


files: dict[int, RentalFile] = {}


class NewFile(BaseModel):
    name: StrictStr
    income: StrictInt
    prior_addresses: list[StrictStr]
    home_address: StrictStr
    signup_day: StrictStr


class StatusChange(BaseModel):
    status: StrictStr


class DeliveryRequest(BaseModel):
    pass


class DailyRequest(BaseModel):
    application_id: StrictInt


@app.exception_handler(RequestValidationError)
async def bad_request(request, error):
    return JSONResponse({"error": "invalid request"}, status_code=422)


@app.exception_handler(HTTPException)
async def failed_request(request, error):
    return JSONResponse({"error": str(error.detail)}, status_code=error.status_code)


def caller(x_user_id: str = Header(...)):
    return x_user_id


def find(identifier: int, owner: str | None = None):
    item = files.get(identifier)
    if item is None or (owner is not None and item.owner != owner):
        raise HTTPException(status_code=404, detail="application not found")
    return item


@app.post("/applications")
def add_file(payload: NewFile, user: str = Depends(caller)):
    identifier = max(files, default=0) + 1
    files[identifier] = RentalFile(
        identifier, user, payload.name, payload.income,
        list(payload.prior_addresses), payload.home_address, payload.signup_day
    )
    logger.info("created application %s", identifier)
    return {"id": identifier}


@app.get("/applications/{id}")
def read_file(id: int, user: str = Depends(caller)):
    return find(id, user).display()


@app.patch("/applications/{id}/status")
def update_file(id: int, payload: StatusChange, user: str = Depends(caller)):
    item = find(id, user)
    if payload.status not in {"submitted", "closed"}:
        raise HTTPException(status_code=422, detail="invalid status")
    if item.status == "closed":
        raise HTTPException(status_code=400, detail="application is closed")
    item.status = payload.status
    logger.info("changed application status %s", id)
    return {"id": id, "status": item.status}


@app.post("/applications/{id}/delivery")
def send_delivery(id: int, payload: DeliveryRequest, user: str = Depends(caller)):
    item = find(id, user)
    if item.status != "submitted":
        raise HTTPException(status_code=400, detail="application is not submitted")
    integrations.send_email(
        to="dispatch@example.test",
        subject="delivery " + str(id),
        body=item.home_address,
    )
    logger.info("requested delivery %s", id)
    return {"id": id, "status": "requested"}


@app.post("/admin/signups/daily")
def report_day(payload: DailyRequest):
    selected = find(payload.application_id)
    count = len([
        item for item in files.values()
        if item.signup_day == selected.signup_day
    ])
    integrations.send_email(
        to="dashboard@example.test",
        subject="signups " + str(selected.identifier),
        body="count " + str(count),
    )
    logger.info("reported daily signups %s", selected.identifier)
    return {
        "application_id": selected.identifier,
        "day": selected.signup_day,
        "count": count,
    }
