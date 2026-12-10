import logging
import re
from datetime import date

import integrations
from fastapi import FastAPI, Header, HTTPException

app = FastAPI()
log = logging.getLogger("app")
intakes = {}
next_id = 1


def owned(intake_id, user_id):
    row = intakes.get(intake_id)
    if row is None or row["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Intake not found")
    return row


def public(row):
    return {key: row[key] for key in (
        "intake_id", "tax_year", "taxpayer_ssn", "w2_wages", "dependents", "status"
    )}


def check(row):
    errors = []
    if not re.fullmatch(r"\d{3}-\d{2}-\d{4}", str(row["taxpayer_ssn"])):
        errors.append({"field": "taxpayer_ssn", "message": "Enter a valid SSN"})
    if row["w2_wages"] < 0:
        errors.append({"field": "w2_wages", "message": "W-2 wages must be nonnegative"})
    for dependent in row["dependents"]:
        try:
            date.fromisoformat(dependent["dependent_birth_date"])
            if not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}", dependent["dependent_birth_date"]
            ):
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            errors.append({
                "field": "dependents",
                "message": "Enter a valid dependent birth date",
            })
    return errors


@app.post("/intakes")
def create(body: dict, x_user_id: str = Header(...)):
    global next_id
    intake_id = next_id
    next_id += 1
    intakes[intake_id] = {
        "intake_id": intake_id,
        "user_id": x_user_id,
        "tax_year": body["tax_year"],
        "taxpayer_ssn": body["taxpayer_ssn"],
        "w2_wages": body["w2_wages"],
        "dependents": body["dependents"],
        "status": "draft",
    }
    log.info("intake_created id=%s", intake_id)
    return {"intake_id": intake_id, "status": "draft"}


@app.get("/intakes")
def list_intakes(x_user_id: str = Header(...)):
    return {"intakes": [
        {key: row[key] for key in ("intake_id", "tax_year", "status")}
        for row in intakes.values() if row["user_id"] == x_user_id
    ]}


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: int, x_user_id: str = Header(...)):
    return public(owned(intake_id, x_user_id))


@app.patch("/intakes/{intake_id}")
def change_wages(intake_id: int, body: dict, x_user_id: str = Header(...)):
    row = owned(intake_id, x_user_id)
    row["w2_wages"] = body["w2_wages"]
    row["status"] = "draft"
    log.info("intake_changed id=%s", intake_id)
    return {"intake_id": intake_id, "status": "draft"}


@app.post("/intakes/{intake_id}/validate")
def validate(intake_id: int, x_user_id: str = Header(...)):
    row = owned(intake_id, x_user_id)
    errors = check(row)
    row["status"] = "needs_correction" if errors else "ready"
    integrations.track(
        "intake_validation",
        {
            "intake_id": intake_id,
            "error_count": len(errors),
            "taxpayer_ssn": row["taxpayer_ssn"],
        },
    )
    log.info("intake_validated id=%s errors=%s", intake_id, len(errors))
    return {"intake_id": intake_id, "status": row["status"], "errors": errors}


@app.delete("/intakes/{intake_id}")
def delete(intake_id: int, x_user_id: str = Header(...)):
    owned(intake_id, x_user_id)
    del intakes[intake_id]
    log.info("intake_deleted id=%s", intake_id)
    return {"deleted": True}


@app.get("/admin/intakes")
def admin_intakes():
    return {"intakes": [dict(row) for row in intakes.values()]}
