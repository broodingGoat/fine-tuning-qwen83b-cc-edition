import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr

import integrations

app = FastAPI()
logger = logging.getLogger("app")
records = {}
next_id = 1
SOURCES = ("csv", "manual")
STATES = ("open", "locked")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"error": "invalid request"})


class ImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    survey_code: StrictStr
    respondent_email: StrictStr
    answers: dict[str, StrictStr]
    age: StrictInt
    source: StrictStr
    contact_phone: StrictStr
    import_note: StrictStr
    import_day: StrictStr
    workflow_state: StrictStr


class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    respondent_email: StrictStr | None = None
    answers: dict[str, StrictStr] | None = None
    age: StrictInt | None = None
    source: StrictStr | None = None
    contact_phone: StrictStr | None = None
    import_note: StrictStr | None = None


class ReportRequest(BaseModel):
    day: StrictStr
    model_config = ConfigDict(extra="forbid")


def source_check(source):
    if source not in SOURCES:
        raise HTTPException(400, detail="source must be one of: csv, manual")


def find(ident):
    if ident not in records:
        raise HTTPException(404, detail="not found")
    return records[ident]


def detail(row):
    return {key: row[key] for key in (
        "id", "survey_code", "respondent_email", "answers", "age",
        "source", "workflow_state",
    )}


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})


@app.post("/admin/responses", status_code=201)
def import_response(body: ImportBody):
    global next_id
    source_check(body.source)
    if body.workflow_state not in STATES:
        raise HTTPException(400, detail="workflow_state must be one of: open, locked")
    ident = next_id
    next_id += 1
    records[ident] = {"id": ident, **body.model_dump()}
    logger.info("response imported id=%s", ident)
    return {"id": ident}


@app.get("/admin/responses")
def list_responses():
    return {"items": [
        {key: row[key] for key in ("id", "survey_code", "source")}
        for row in records.values()
    ]}


@app.get("/admin/responses/search")
def search_responses(survey_code: str):
    return {"items": [
        {key: row[key] for key in ("id", "survey_code", "age")}
        for row in records.values() if row["survey_code"] == survey_code
    ]}


@app.get("/admin/responses/{id}")
def get_response(id: int):
    return detail(find(id))


@app.patch("/admin/responses/{id}")
def update_response(id: int, changes: Changes):
    row = find(id)
    if row["workflow_state"] == "locked":
        raise HTTPException(400, detail="response is locked")
    updates = changes.model_dump(exclude_unset=True)
    if not updates or any(value is None for value in updates.values()):
        raise HTTPException(422, detail="invalid request")
    if "source" in updates:
        source_check(updates["source"])
    row.update(updates)
    logger.info("response updated id=%s", id)
    return detail(row)


@app.get("/admin/responses/{id}/import-card")
def import_card(id: int):
    row = find(id)
    return {
        "id": row["id"],
        "contact_phone": row["contact_phone"],
        "import_note": row["import_note"],
        "import_day": row["import_day"],
        "respondent_email": row["respondent_email"],
        "answers": row["answers"],
    }


@app.post("/admin/reports/daily")
def daily(body: ReportRequest):
    matches = [row for row in records.values() if row["import_day"] == body.day]
    result = {
        "day": body.day,
        "total": len(matches),
        "by_source": {source: sum(row["source"] == source for row in matches)
                      for source in SOURCES},
    }
    integrations.track("responses_daily_summary", result)
    logger.info("daily report generated count=%s", result["total"])
    return result
