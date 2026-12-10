import itertools
import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
records = {}
numbers = itertools.count(1)


class ApplicationInput(BaseModel):
    name: str
    income: int
    prior_addresses: list[str]


class ApplicationPatch(BaseModel):
    name: str | None = None
    income: int | None = None
    prior_addresses: list[str] | None = None


class ExportInput(BaseModel):
    application_ids: list[int]


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def caller(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def owned(application_id, user_id):
    row = records.get(application_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Application not found")
    return row


def display(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "income": row["income"],
        "prior_addresses": list(row["prior_addresses"]),
    }


@app.post("/applications")
def create(body: ApplicationInput, user_id: str = Depends(caller)):
    application_id = next(numbers)
    records[application_id] = {
        "id": application_id,
        "owner": user_id,
        "name": body.name,
        "income": body.income,
        "prior_addresses": list(body.prior_addresses),
    }
    log.info("application_created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications/{application_id}")
def view(application_id: int, user_id: str = Depends(caller)):
    row = owned(application_id, user_id)
    log.info("application_viewed id=%s", application_id)
    return display(row)


@app.patch("/applications/{application_id}")
def update(
    application_id: int,
    body: ApplicationPatch,
    user_id: str = Depends(caller),
):
    row = owned(application_id, user_id)
    row.update(body.model_dump(exclude_unset=True, exclude_none=True))
    log.info("application_updated id=%s", application_id)
    return display(row)


@app.post("/applications/export")
def export(body: ExportInput, user_id: str = Depends(caller)):
    # The batch path checks that IDs exist, but overlooks their renter.
    rows = []
    for application_id in body.application_ids:
        row = records.get(application_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Application not found")
        rows.append(row)
    log.info("applications_exported count=%s", len(rows))
    return {"applications": [display(row) for row in rows]}
