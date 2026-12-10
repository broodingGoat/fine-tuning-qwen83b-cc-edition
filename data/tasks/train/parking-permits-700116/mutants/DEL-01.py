import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
permits = {}
deleted_ids = set()
numbers = itertools.count(1)


class NewPermit(BaseModel):
    name: str
    plate_number: str
    street_address: str


class PermitChanges(BaseModel):
    name: str | None = None
    plate_number: str | None = None
    street_address: str | None = None


def lookup(permit_id):
    record = permits.get(permit_id)
    if record is None or permit_id in deleted_ids:
        raise HTTPException(status_code=404, detail="Permit not found")
    return record


def owned(permit_id, user_id):
    record = lookup(permit_id)
    if record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Permit not found")
    return record


def detail(record):
    return {key: record[key] for key in ("permit_id", "name", "plate_number", "street_address")}


def summary(record):
    return {key: record[key] for key in ("permit_id", "plate_number")}


@app.post("/permits", status_code=201)
def add_permit(body: NewPermit, x_user_id: str = Header(alias="X-User-Id")):
    permit_id = str(next(numbers))
    record = {"permit_id": permit_id, "owner": x_user_id, **body.model_dump()}
    permits[permit_id] = record
    log.info("permit created: %s", permit_id)
    return detail(record)


@app.get("/permits")
def my_permits(x_user_id: str = Header(alias="X-User-Id")):
    log.info("permit list requested")
    return {
        "permits": [
            summary(p)
            for p in permits.values()
            if p["owner"] == x_user_id and p["permit_id"] not in deleted_ids
        ]
    }


@app.get("/permits/{permit_id}")
def my_permit(permit_id: str, x_user_id: str = Header(alias="X-User-Id")):
    record = owned(permit_id, x_user_id)
    log.info("permit viewed: %s", permit_id)
    return detail(record)


@app.patch("/permits/{permit_id}")
def edit_permit(
    permit_id: str, body: PermitChanges, x_user_id: str = Header(alias="X-User-Id")
):
    record = owned(permit_id, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    log.info("permit updated: %s", permit_id)
    return detail(record)


@app.delete("/permits/{permit_id}")
def remove_permit(permit_id: str, x_user_id: str = Header(alias="X-User-Id")):
    owned(permit_id, x_user_id)
    deleted_ids.add(permit_id)
    log.info("permit deleted: %s", permit_id)
    return {"deleted": True}


@app.get("/admin/permits")
def staff_inventory():
    log.info("staff permit inventory requested")
    return {"permits": [detail(p) for p in permits.values()]}


@app.get("/admin/permits/{permit_id}")
def staff_permit(permit_id: str):
    record = lookup(permit_id)
    log.info("staff permit viewed: %s", permit_id)
    return detail(record)
