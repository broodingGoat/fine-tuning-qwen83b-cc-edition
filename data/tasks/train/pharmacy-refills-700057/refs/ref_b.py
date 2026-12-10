import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
entries = {}
choices = {}
numbers = count(1)


class Batch(BaseModel):
    rows: list[dict]


class Switch(BaseModel):
    analytics_opt_in: bool


def summary(entry):
    return {
        "id": entry["id"],
        "name": entry["name"],
        "drug": entry["drug"],
        "prescriber": entry["prescriber"],
    }


@app.post("/imports")
def receive(batch: Batch, x_user_id: str = Header(...)):
    accepted = 0
    rejected = 0
    for candidate in batch.rows:
        keys = ("name", "dob", "drug", "prescriber")
        if any(
            not isinstance(candidate.get(key), str)
            or not candidate[key].strip()
            for key in keys
        ):
            rejected += 1
            continue
        identifier = next(numbers)
        entries[identifier] = {
            "id": identifier,
            "owner": x_user_id,
            **{key: candidate[key] for key in keys},
        }
        accepted += 1

    result = {"imported": accepted, "rejected": rejected}
    log.info("import completed")
    if choices.get(x_user_id) is True:
        integrations.track("import_completed", result.copy())
    return result


@app.get("/refills")
def index(x_user_id: str = Header(...)):
    return {
        "requests": [
            summary(entry)
            for entry in entries.values()
            if entry["owner"] == x_user_id
        ]
    }


@app.get("/refills/{id}")
def show(id: int, x_user_id: str = Header(...)):
    entry = entries.get(id)
    if not entry or entry["owner"] != x_user_id:
        raise HTTPException(404, "Not found")
    return {
        **summary(entry),
        "dob": entry["dob"],
    }


@app.get("/preferences/analytics")
def read_switch(x_user_id: str = Header(...)):
    return {"analytics_opt_in": choices.get(x_user_id, False)}


@app.put("/preferences/analytics")
def write_switch(body: Switch, x_user_id: str = Header(...)):
    choices[x_user_id] = body.analytics_opt_in
    log.info("analytics preference changed")
    return {"analytics_opt_in": body.analytics_opt_in}
