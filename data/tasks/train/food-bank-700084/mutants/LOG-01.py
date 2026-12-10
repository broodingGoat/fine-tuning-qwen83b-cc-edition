import itertools
import logging

from fastapi import Body, FastAPI, Header, HTTPException


app = FastAPI()
log = logging.getLogger("app")
intakes = {}
ids = itertools.count(1)

CREATE_FIELDS = {
    "contact_email",
    "emergency_contact_phone",
    "birth_date",
    "client_reference",
    "household_size",
    "monthly_income",
    "street_address",
    "delivery_notes",
}
EDIT_FIELDS = {"household_size", "monthly_income", "street_address", "delivery_notes"}
NONEMPTY = {
    "contact_email",
    "emergency_contact_phone",
    "birth_date",
    "client_reference",
    "street_address",
}


def valid_field(name, value):
    if name == "household_size":
        return type(value) is int and value > 0
    if name == "monthly_income":
        return type(value) is int and value >= 0
    if name == "delivery_notes":
        return isinstance(value, str)
    return name in NONEMPTY and isinstance(value, str) and bool(value.strip())


def validate(data, fields, complete, message):
    keys = set(data)
    if (keys != fields if complete else not keys or not keys <= fields):
        # Include the submitted form in the diagnostic for validation failures.
        log.warning("rejected form: %s", data)
        raise HTTPException(400, message)
    if not all(valid_field(key, value) for key, value in data.items()):
        log.warning("rejected form: %s", data)
        raise HTTPException(400, message)


def find(intake_id, user_id):
    record = intakes.get(intake_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(404, "Intake not found")
    return record


@app.post("/intakes", status_code=201)
def create_intake(data: dict = Body(...), x_user_id: str = Header(...)):
    validate(data, CREATE_FIELDS, True, "Invalid intake")
    intake_id = next(ids)
    intakes[intake_id] = {"owner": x_user_id, "status": "pending", **data}
    log.info("intake created id=%s", intake_id)
    return {"intake_id": intake_id, "status": "pending"}


@app.get("/intakes/{intake_id}")
def read_intake(intake_id: int, x_user_id: str = Header(...)):
    record = find(intake_id, x_user_id)
    log.info("intake viewed id=%s", intake_id)
    return {
        "intake_id": intake_id,
        **{field: record[field] for field in CREATE_FIELDS},
        "status": record["status"],
    }


@app.patch("/intakes/{intake_id}")
def correct_intake(
    intake_id: int, data: dict = Body(...), x_user_id: str = Header(...)
):
    record = find(intake_id, x_user_id)
    validate(data, EDIT_FIELDS, False, "Invalid correction")
    record.update(data)
    log.info("intake corrected id=%s", intake_id)
    return {"intake_id": intake_id, **{field: record[field] for field in EDIT_FIELDS}}


@app.post("/intakes/{intake_id}/estimate")
def estimate(
    intake_id: int, data: dict = Body(...), x_user_id: str = Header(...)
):
    record = find(intake_id, x_user_id)
    if set(data) != {"service"} or data["service"] not in ("pantry", "delivery"):
        raise HTTPException(400, "Invalid service")
    eligible = record["monthly_income"] <= 900 * record["household_size"]
    boxes = (1 if record["household_size"] <= 2 else 2) if eligible else 0
    log.info("intake estimated id=%s", intake_id)
    return {
        "intake_id": intake_id,
        "service": data["service"],
        "eligible": eligible,
        "weekly_boxes": boxes,
    }


@app.get("/admin/intakes/count")
def intake_count():
    log.info("intake count viewed")
    return {"count": len(intakes)}
