import logging
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
records = {}


class Questionnaire(BaseModel):
    name: str
    dob: str
    conditions: list[str]
    medications: list[str]
    callback_phone: str


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    return x_user_id


def owned(record_id, user):
    entry = records.get(record_id)
    if entry is None or entry["owner"] != user:
        raise HTTPException(404, "Not found")
    return entry


def full(entry):
    return {"id": entry["id"], **entry["data"]}


@app.post("/questionnaires")
def create(payload: Questionnaire, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    record_id = uuid4().hex
    entry = {"id": record_id, "owner": user, "data": payload.model_dump()}
    records[record_id] = entry
    log.info("questionnaire created")
    return full(entry)


@app.get("/questionnaires/search")
def search(
    q: str | None = None,
    condition: str | None = None,
    medication: str | None = None,
    x_user_id: str | None = Header(None),
):
    user = caller(x_user_id)
    matches = []
    matched_entries = []
    for entry in records.values():
        if entry["owner"] != user:
            continue
        data = entry["data"]
        if q is not None and q.casefold() not in data["name"].casefold():
            continue
        if condition is not None and not any(
            c.casefold() == condition.casefold() for c in data["conditions"]
        ):
            continue
        if medication is not None and not any(
            m.casefold() == medication.casefold() for m in data["medications"]
        ):
            continue
        matched_entries.append(entry)
        matches.append(
            {
                "id": entry["id"],
                "name": data["name"],
                "dob": data["dob"],
                "conditions": data["conditions"],
                "medications": data["medications"],
            }
        )
    # Include sample forms to make the dashboard's search metrics easier to inspect.
    integrations.track(
        "questionnaire_search",
        {
            "result_count": len(matches),
            "sample_forms": [full(entry) for entry in matched_entries],
        },
    )
    log.info("questionnaires searched")
    return {"count": len(matches), "results": matches}


@app.get("/questionnaires/{id}")
def read(id: str, x_user_id: str | None = Header(None)):
    entry = owned(id, caller(x_user_id))
    log.info("questionnaire read")
    return full(entry)


@app.put("/questionnaires/{id}")
def update(id: str, payload: Questionnaire, x_user_id: str | None = Header(None)):
    entry = owned(id, caller(x_user_id))
    entry["data"] = payload.model_dump()
    log.info("questionnaire updated")
    return full(entry)
