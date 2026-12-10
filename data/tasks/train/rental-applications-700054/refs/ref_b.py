import itertools
import logging
from dataclasses import dataclass, field

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


logger = logging.getLogger("app")
app = FastAPI()
next_number = itertools.count(1)
by_renter = {}


@dataclass
class RentalApplication:
    id: int
    name: str
    income: int
    prior_addresses: list[str] = field(default_factory=list)

    def as_json(self):
        return {
            "id": self.id,
            "name": self.name,
            "income": self.income,
            "prior_addresses": self.prior_addresses[:],
        }


class NewApplication(BaseModel):
    name: str
    income: int
    prior_addresses: list[str]


class Changes(BaseModel):
    name: str | None = None
    income: int | None = None
    prior_addresses: list[str] | None = None


class Batch(BaseModel):
    application_ids: list[int]


@app.exception_handler(RequestValidationError)
async def bad_request(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def server_error(request, error):
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def renter(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, detail="Authentication required")
    return x_user_id


def find(renter_id, application_id):
    application = by_renter.get(renter_id, {}).get(application_id)
    if application is None:
        raise HTTPException(404, detail="Application not found")
    return application


@app.post("/applications")
def add(payload: NewApplication, renter_id: str = Depends(renter)):
    number = next(next_number)
    application = RentalApplication(
        number, payload.name, payload.income, payload.prior_addresses[:]
    )
    by_renter.setdefault(renter_id, {})[number] = application
    logger.info("application_created id=%s", number)
    return {"id": number}


@app.get("/applications/{application_id}")
def retrieve(application_id: int, renter_id: str = Depends(renter)):
    application = find(renter_id, application_id)
    logger.info("application_viewed id=%s", application_id)
    return application.as_json()


@app.patch("/applications/{application_id}")
def revise(
    application_id: int,
    payload: Changes,
    renter_id: str = Depends(renter),
):
    application = find(renter_id, application_id)
    for key, value in payload.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(application, key, value)
    logger.info("application_updated id=%s", application_id)
    return application.as_json()


@app.post("/applications/export")
def batch_export(payload: Batch, renter_id: str = Depends(renter)):
    applications = [find(renter_id, number) for number in payload.application_ids]
    result = [application.as_json() for application in applications]
    logger.info("applications_exported count=%s", len(result))
    return {"applications": result}
