import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
rows = []
counter = 0

CREATE_FIELDS = {
    "survey_code": str,
    "respondent_email": str,
    "answers": dict,
    "age": int,
    "source": str,
    "contact_phone": str,
    "import_note": str,
    "import_day": str,
    "workflow_state": str,
}
EDIT_FIELDS = {
    key: CREATE_FIELDS[key]
    for key in ("respondent_email", "answers", "age", "source",
                "contact_phone", "import_note")
}


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def read_object(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if type(value) is dict else None


def valid(data, schema, exact=False):
    if data is None or (exact and set(data) != set(schema)):
        return False
    if not exact and (not data or set(data) - set(schema)):
        return False
    for name, value in data.items():
        if type(value) is not schema[name]:
            return False
        if name == "answers" and not all(
            type(k) is str and type(v) is str for k, v in value.items()
        ):
            return False
    return True


def locate(ident):
    if not ident.isdecimal():
        return None, failure(422, "invalid request")
    row = next((item for item in rows if item["id"] == int(ident)), None)
    if row is None:
        return None, failure(404, "not found")
    return row, None


def select(row, fields):
    return {field: row[field] for field in fields}


DETAIL = ("id", "survey_code", "respondent_email", "answers", "age",
          "source", "workflow_state")
CARD = ("id", "contact_phone", "import_note", "import_day")


@app.post("/admin/responses")
async def insert(request: Request):
    global counter
    data = await read_object(request)
    if not valid(data, CREATE_FIELDS, exact=True):
        return failure(422, "invalid request")
    if data["source"] not in ("csv", "manual"):
        return failure(400, "source must be one of: csv, manual")
    if data["workflow_state"] not in ("open", "locked"):
        return failure(400, "workflow_state must be one of: open, locked")
    counter += 1
    rows.append({"id": counter, **data})
    log.info("response imported id=%s", counter)
    return JSONResponse({"id": counter}, status_code=201)


@app.get("/admin/responses")
def listing():
    return {"items": [select(row, ("id", "survey_code", "source")) for row in rows]}


@app.get("/admin/responses/search")
def search(request: Request):
    code = request.query_params.get("survey_code")
    if code is None:
        return failure(422, "invalid request")
    return {"items": [
        select(row, ("id", "survey_code", "age"))
        for row in rows if row["survey_code"] == code
    ]}


@app.get("/admin/responses/{id}")
def detail(id: str):
    row, error = locate(id)
    return error if error is not None else select(row, DETAIL)


@app.patch("/admin/responses/{id}")
async def edit(id: str, request: Request):
    row, error = locate(id)
    if error is not None:
        return error
    if row["workflow_state"] == "locked":
        return failure(400, "response is locked")
    data = await read_object(request)
    if not valid(data, EDIT_FIELDS):
        return failure(422, "invalid request")
    if "source" in data and data["source"] not in ("csv", "manual"):
        return failure(400, "source must be one of: csv, manual")
    row.update(data)
    log.info("response updated id=%s", row["id"])
    return select(row, DETAIL)


@app.get("/admin/responses/{id}/import-card")
def card(id: str):
    row, error = locate(id)
    return error if error is not None else select(row, CARD)


@app.post("/admin/reports/daily")
async def report(request: Request):
    data = await read_object(request)
    if not valid(data, {"day": str}, exact=True):
        return failure(422, "invalid request")
    matching = [row for row in rows if row["import_day"] == data["day"]]
    result = {
        "day": data["day"],
        "total": len(matching),
        "by_source": {
            "csv": sum(row["source"] == "csv" for row in matching),
            "manual": sum(row["source"] == "manual" for row in matching),
        },
    }
    integrations.track("responses_daily_summary", result)
    log.info("daily report generated count=%s", len(matching))
    return result
