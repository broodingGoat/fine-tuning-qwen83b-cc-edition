import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
app.state.requests = {}
app.state.preferences = {}
app.state.next_id = 1

FIELDS = ("name", "dob", "drug", "prescriber")


class ImportBody(BaseModel):
    rows: list[dict]


class PreferenceBody(BaseModel):
    analytics_opt_in: bool


def valid(row):
    return all(
        isinstance(row.get(field), str) and row[field].strip()
        for field in FIELDS
    )


@app.post("/imports")
def import_rows(body: ImportBody, x_user_id: str = Header(...)):
    imported = rejected = 0
    for row in body.rows:
        if not valid(row):
            rejected += 1
            continue
        request_id = app.state.next_id
        app.state.next_id += 1
        app.state.requests[request_id] = {
            "id": request_id,
            "owner": x_user_id,
            **{field: row[field] for field in FIELDS},
        }
        imported += 1
    logger.info("import completed")
    if app.state.preferences.get(x_user_id, False):
        integrations.track(
            "import_completed", {"imported": imported, "rejected": rejected}
        )
    return {"imported": imported, "rejected": rejected}


@app.get("/refills")
def list_refills(x_user_id: str = Header(...)):
    return {
        "requests": [
            {field: record[field] for field in ("id", "name", "drug", "prescriber")}
            for record in app.state.requests.values()
            if record["owner"] == x_user_id
        ]
    }


@app.get("/refills/{id}")
def get_refill(id: int, x_user_id: str = Header(...)):
    record = app.state.requests.get(id)
    if record is None or record["owner"] != x_user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return {field: record[field] for field in ("id", *FIELDS)}


@app.get("/preferences/analytics")
def get_preference(x_user_id: str = Header(...)):
    return {"analytics_opt_in": app.state.preferences.get(x_user_id, False)}


@app.put("/preferences/analytics")
def set_preference(body: PreferenceBody, x_user_id: str = Header(...)):
    app.state.preferences[x_user_id] = body.analytics_opt_in
    logger.info("analytics preference changed")
    return {"analytics_opt_in": body.analytics_opt_in}
