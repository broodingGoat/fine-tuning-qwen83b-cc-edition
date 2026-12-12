import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

app = FastAPI()
logger = logging.getLogger("app")
requests_by_id = {}
parts_by_id = {}
request_counter = 0
part_counter = 0


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail": "invalid input"}, status_code=400)


class CreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr
    dob: StrictStr
    expedited: StrictBool = False
    note: StrictStr = ""


class ChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: StrictStr | None = None
    dob: StrictStr | None = None
    expedited: StrictBool | None = None
    note: StrictStr | None = None
    status: StrictStr | None = None

    @model_validator(mode="after")
    def reject_explicit_nulls(self):
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError("invalid input")
        return self


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drug: StrictStr
    quantity: StrictInt = Field(gt=0)


class PartsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prescriber: StrictStr
    items: list[Line] = Field(min_length=1)


def reject(status, message):
    raise HTTPException(status_code=status, detail=message)


def caller(value):
    if not value:
        reject(400, "missing user header")
    return value


def find(rid, header):
    user = caller(header)
    entry = requests_by_id.get(rid)
    if entry is None or entry["owner"] != user:
        reject(404, "request not found")
    return entry


def visible(entry):
    return {key: value for key, value in entry.items() if key != "owner"}


@app.post("/requests", status_code=201)
def new_request(body: CreateRequest, x_user_id: str | None = Header(None)):
    global request_counter
    user = caller(x_user_id)
    request_counter += 1
    rid = request_counter
    requests_by_id[rid] = {
        "id": rid,
        "owner": user,
        **body.model_dump(),
        "status": "open",
    }
    logger.info("created request %s", rid)
    return {"id": rid}


@app.get("/requests/{rid}")
def read_request(rid: int, x_user_id: str | None = Header(None)):
    return visible(find(rid, x_user_id))


@app.get("/requests/{rid}/summary")
def read_summary(rid: int, x_user_id: str | None = Header(None)):
    entry = find(rid, x_user_id)
    return {"id": entry["id"], "name": entry["name"], "status": entry["status"]}


@app.patch("/requests/{rid}")
def change_request(
    rid: int, body: ChangeRequest, x_user_id: str | None = Header(None)
):
    entry = find(rid, x_user_id)
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] not in ("open", "closed"):
        reject(422, "invalid status")
    if entry["status"] == "closed":
        reject(409, "request is closed")
    entry.update(changes)
    logger.info("updated request %s", rid)
    return visible(entry)


@app.post("/requests/{rid}/parts", status_code=201)
def new_parts(
    rid: int, body: PartsRequest, x_user_id: str | None = Header(None)
):
    global part_counter
    entry = find(rid, x_user_id)
    if entry["status"] == "closed":
        reject(409, "request is closed")
    part_counter += 1
    pid = part_counter
    stored = {"id": pid, "request_id": rid, **body.model_dump()}
    parts_by_id[pid] = stored
    logger.info("created parts request %s", pid)
    return {
        "id": pid,
        "request_id": rid,
        "total": sum(item["quantity"] for item in stored["items"]),
    }
