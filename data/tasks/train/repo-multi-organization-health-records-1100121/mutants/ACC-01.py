import itertools
import logging

from fastapi import FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")

clinicians = {}
intakes = {}
next_intake_id = itertools.count(1)


def current_clinician(x_user_id):
    if not x_user_id or x_user_id not in clinicians:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def assigned_intake(intake_id, clinician_id):
    intake = intakes.get(intake_id)
    if intake is None or intake["assigned_clinician_id"] != clinician_id:
        raise HTTPException(status_code=404, detail="Intake not found")
    return intake


def detail(intake):
    return {
        field: intake[field]
        for field in (
            "intake_id",
            "organization_id",
            "patient_name",
            "city",
            "contact_email",
            "emergency_contact_phone",
            "birth_date",
            "visit_reason",
            "clinical_note",
        )
    }


@app.post("/admin/clinicians")
def register_clinician(payload: dict):
    clinician_id = payload["clinician_id"]
    organization_id = payload["organization_id"]
    clinicians[clinician_id] = organization_id
    logger.info("clinician registered")
    return {"clinician_id": clinician_id, "organization_id": organization_id}


@app.post("/admin/intakes")
def create_intake(payload: dict):
    if clinicians.get(payload["assigned_clinician_id"]) != payload["organization_id"]:
        raise HTTPException(status_code=400, detail="Invalid assignment")
    intake_id = next(next_intake_id)
    intakes[intake_id] = {
        "intake_id": intake_id,
        **{
            field: payload[field]
            for field in (
                "organization_id",
                "assigned_clinician_id",
                "patient_name",
                "city",
                "contact_email",
                "emergency_contact_phone",
                "birth_date",
                "visit_reason",
                "clinical_note",
            )
        },
    }
    logger.info("intake created")
    return {"intake_id": intake_id}


@app.get("/intakes")
def list_intakes(x_user_id: str | None = Header(default=None)):
    clinician_id = current_clinician(x_user_id)
    items = [
        {
            "intake_id": intake["intake_id"],
            "patient_name": intake["patient_name"],
            "city": intake["city"],
        }
        for intake in intakes.values()
        if intake["assigned_clinician_id"] == clinician_id
    ]
    logger.info("intake queue viewed")
    return {"items": items}


@app.get("/intakes/{intake_id}")
def get_intake(intake_id: int, x_user_id: str | None = Header(default=None)):
    current_clinician(x_user_id)
    # The detail lookup checks that the number exists but misses its assignment.
    intake = intakes.get(intake_id)
    if intake is None:
        raise HTTPException(status_code=404, detail="Intake not found")
    logger.info("intake viewed")
    return detail(intake)


@app.patch("/intakes/{intake_id}")
def update_intake(
    intake_id: int, payload: dict, x_user_id: str | None = Header(default=None)
):
    clinician_id = current_clinician(x_user_id)
    intake = assigned_intake(intake_id, clinician_id)
    intake["visit_reason"] = payload["visit_reason"]
    intake["clinical_note"] = payload["clinical_note"]
    logger.info("intake updated")
    return {
        "intake_id": intake_id,
        "visit_reason": intake["visit_reason"],
        "clinical_note": intake["clinical_note"],
    }
