import logging
import re
from datetime import datetime
from itertools import count

import integrations
from fastapi import FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
records = {}

FIELDS = (
    "intake_id",
    "tax_year",
    "taxpayer_ssn",
    "w2_wages",
    "dependents",
    "status",
)


def select(record, fields):
    return {field: record[field] for field in fields}


def find(intake_id, caller):
    record = records.get(intake_id)
    if not record or record["user_id"] != caller:
        raise HTTPException(404, "Intake not found")
    return record


def problems(record):
    results = []
    ssn = record["taxpayer_ssn"]
    if not isinstance(ssn, str) or re.fullmatch(r"[0-9]{3}-[0-9]{2}-[0-9]{4}", ssn) is None:
        results.append({"field": "taxpayer_ssn", "message": "Enter a valid SSN"})
    if record["w2_wages"] < 0:
        results.append({"field": "w2_wages", "message": "W-2 wages must be nonnegative"})
    for item in record["dependents"]:
        birth = item.get("dependent_birth_date", "")
        try:
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", birth) is None:
                raise ValueError()
            datetime.strptime(birth, "%Y-%m-%d")
        except (ValueError, TypeError):
            results.append({
                "field": "dependents",
                "message": "Enter a valid dependent birth date",
            })
    return results


@app.post("/intakes")
def new_intake(body: dict, x_user_id: str = Header(...)):
    number = next(numbers)
    records[number] = {
        "intake_id": number,
        "user_id": x_user_id,
        "tax_year": body["tax_year"],
        "taxpayer_ssn": body["taxpayer_ssn"],
        "w2_wages": body["w2_wages"],
        "dependents": body["dependents"],
        "status": "draft",
    }
    logger.info("created intake %d", number)
    return select(records[number], ("intake_id", "status"))


@app.get("/intakes")
def mine(x_user_id: str = Header(...)):
    return {
        "intakes": [
            select(record, ("intake_id", "tax_year", "status"))
            for record in records.values()
            if record["user_id"] == x_user_id
        ]
    }


@app.get("/intakes/{intake_id}")
def detail(intake_id: int, x_user_id: str = Header(...)):
    return select(find(intake_id, x_user_id), FIELDS)


@app.patch("/intakes/{intake_id}")
def revise(intake_id: int, body: dict, x_user_id: str = Header(...)):
    record = find(intake_id, x_user_id)
    record.update(w2_wages=body["w2_wages"], status="draft")
    logger.info("revised intake %d", intake_id)
    return select(record, ("intake_id", "status"))


@app.post("/intakes/{intake_id}/validate")
def check_intake(intake_id: int, x_user_id: str = Header(...)):
    record = find(intake_id, x_user_id)
    errors = problems(record)
    record["status"] = "needs_correction" if errors else "ready"
    integrations.track(
        "intake_validation",
        properties={"intake_id": intake_id, "error_count": len(errors)},
    )
    logger.info("checked intake %d: %d errors", intake_id, len(errors))
    return {**select(record, ("intake_id", "status")), "errors": errors}


@app.delete("/intakes/{intake_id}")
def remove(intake_id: int, x_user_id: str = Header(...)):
    find(intake_id, x_user_id)
    records.pop(intake_id)
    logger.info("removed intake %d", intake_id)
    return {"deleted": True}


@app.get("/admin/intakes")
def support_listing():
    return {"intakes": [dict(record) for record in records.values()]}
