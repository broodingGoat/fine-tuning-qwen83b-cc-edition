import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator

app = FastAPI()
logger = logging.getLogger("app")
records = {}
serials = {"export": 0, "kit": 0}


def nonempty(value):
    if not value.strip():
        raise ValueError("empty")
    return value


class ExportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: StrictStr
    salary: StrictInt = Field(gt=0)
    ready: StrictBool = False
    tax_id: StrictStr = ""

    @field_validator("employee_id")
    @classmethod
    def check_employee(cls, value):
        return nonempty(value)


class ExportPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: StrictStr | None = None
    salary: StrictInt | None = Field(default=None, gt=0)
    ready: StrictBool | None = None
    tax_id: StrictStr | None = None

    @field_validator("employee_id")
    @classmethod
    def check_employee(cls, value):
        if value is None:
            raise ValueError("invalid")
        return nonempty(value)

    @field_validator("salary", "ready", "tax_id")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("invalid")
        return value


class KitLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: StrictStr
    quantity: StrictInt = Field(gt=0)

    @field_validator("code")
    @classmethod
    def check_code(cls, value):
        return nonempty(value)


class KitBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["preview", "release"]
    items: list[KitLine] = Field(min_length=1)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    if any(part == "kind" for issue in exc.errors() for part in issue["loc"]):
        return JSONResponse(status_code=422, content={"error": "invalid kind"})
    return JSONResponse(status_code=422, content={"error": "invalid input"})


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


def owned(export_id, user):
    row = records.get(export_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="export not found")
    return row["data"]


@app.post("/exports", status_code=201)
def add_export(body: ExportCreate, x_user_id: str = Header(...)):
    serials["export"] += 1
    number = serials["export"]
    data = {"id": number, **body.model_dump()}
    records[number] = {"owner": x_user_id, "data": data}
    logger.info("export created %d", number)
    return {"id": number}


@app.get("/exports/{export_id}")
def detail(export_id: int, x_user_id: str = Header(...)):
    data = owned(export_id, x_user_id)
    logger.info("export viewed %d", export_id)
    return data.copy()


@app.patch("/exports/{export_id}")
def change(export_id: int, body: ExportPatch, x_user_id: str = Header(...)):
    data = owned(export_id, x_user_id)
    data.update(body.model_dump(exclude_unset=True))
    logger.info("export updated %d", export_id)
    return data.copy()


@app.post("/exports/{export_id}/kits", status_code=201)
def add_batch(export_id: int, body: KitBatch, x_user_id: str = Header(...)):
    data = owned(export_id, x_user_id)
    if not data["ready"]:
        raise HTTPException(status_code=409, detail="export not ready")
    serials["kit"] += 1
    number = serials["kit"]
    logger.info("kit batch created %d", number)
    return {
        "id": number, "export_id": export_id, "kind": body.kind,
        "total": sum(line.quantity for line in body.items),
    }
