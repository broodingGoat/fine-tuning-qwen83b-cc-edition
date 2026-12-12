import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt, StrictStr

app = FastAPI()
log = logging.getLogger("app")
records = {}
owners = {}
requests = {}
next_application = 1
next_request = 1


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(
        status_code=exc.status_code, content={"error": str(exc.detail)}
    )


class NewApplication(BaseModel):
    name: StrictStr
    income: StrictInt
    prior_address: StrictStr | None = None
    years_at_address: StrictInt = 0


class ApplicationChanges(BaseModel):
    name: StrictStr | None = None
    income: StrictInt | None = None
    prior_address: StrictStr | None = None
    years_at_address: StrictInt | None = None
    stage: StrictStr | None = None


class PartLine(BaseModel):
    part_name: StrictStr
    quantity: StrictInt = Field(gt=0)


class NewPartsRequest(BaseModel):
    items: list[PartLine] = Field(min_length=1)
    shipping_mode: StrictStr


def owned(id, user, for_edit=False):
    record = records.get(id)
    if record is None:
        raise HTTPException(404, "application not found")
    if owners[id] != user:
        # A diagnostic added to edit errors inadvertently exposes the applicant.
        if for_edit:
            raise HTTPException(404, f"application not found: {record['name']}")
        raise HTTPException(404, "application not found")
    return record


@app.post("/applications")
def create(body: NewApplication, x_user_id: str = Header()):
    global next_application
    id = next_application
    next_application += 1
    records[id] = {"id": id, **body.model_dump(), "stage": "draft"}
    owners[id] = x_user_id
    log.info("application created id=%s", id)
    return {"id": id}


@app.get("/applications/{id}")
def detail(id: int, x_user_id: str = Header()):
    return dict(owned(id, x_user_id))


@app.patch("/applications/{id}")
def change(id: int, body: ApplicationChanges, x_user_id: str = Header()):
    record = owned(id, x_user_id, for_edit=True)
    if record["stage"] == "submitted":
        raise HTTPException(409, "application already submitted")
    changes = body.model_dump(exclude_unset=True)
    if "stage" in changes and changes["stage"] not in ("draft", "submitted"):
        raise HTTPException(400, "stage must be one of: draft, submitted")
    if any(changes.get(key) is None for key in
           ("name", "income", "years_at_address", "stage") if key in changes):
        raise HTTPException(422, "invalid input")
    record.update(changes)
    log.info("application changed id=%s", id)
    return dict(record)


@app.post("/applications/{id}/parts-requests")
def parts(id: int, body: NewPartsRequest, x_user_id: str = Header()):
    global next_request
    record = owned(id, x_user_id)
    if record["stage"] == "submitted":
        raise HTTPException(409, "application already submitted")
    if body.shipping_mode not in ("pickup", "courier"):
        raise HTTPException(400, "shipping_mode must be one of: pickup, courier")
    request_id = next_request
    next_request += 1
    items = [item.model_dump() for item in body.items]
    result = {
        "id": request_id,
        "application_id": id,
        "items": items,
        "shipping_mode": body.shipping_mode,
        "total": sum(item["quantity"] for item in items),
    }
    requests[request_id] = result
    log.info("parts request created id=%s application_id=%s", request_id, id)
    return dict(result)
