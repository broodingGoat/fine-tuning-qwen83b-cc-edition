import logging
from dataclasses import dataclass

from fastapi import Body, FastAPI, Header, HTTPException


app = FastAPI()
events = logging.getLogger("app")

REQUIRED = (
    "contact_email",
    "emergency_contact_phone",
    "birth_date",
    "client_reference",
    "household_size",
    "monthly_income",
    "street_address",
    "delivery_notes",
)
CORRECTABLE = (
    "household_size",
    "monthly_income",
    "street_address",
    "delivery_notes",
)


@dataclass
class Entry:
    owner: str
    values: dict
    status: str = "pending"


class Registry:
    def __init__(self):
        self.entries = {}
        self.next_id = 1

    def add(self, owner, values):
        intake_id = self.next_id
        self.next_id += 1
        self.entries[intake_id] = Entry(owner, values.copy())
        return intake_id

    def belonging_to(self, intake_id, owner):
        entry = self.entries.get(intake_id)
        if entry is None or entry.owner != owner:
            raise HTTPException(status_code=404, detail="Intake not found")
        return entry


registry = Registry()


def problem(message):
    raise HTTPException(status_code=400, detail=message)


def check_values(values, creating):
    permitted = set(REQUIRED if creating else CORRECTABLE)
    supplied = set(values)
    if (supplied != permitted) if creating else (not supplied or not supplied <= permitted):
        problem("Invalid intake" if creating else "Invalid correction")

    for field, value in values.items():
        if field == "household_size":
            good = type(value) is int and value > 0
        elif field == "monthly_income":
            good = type(value) is int and value >= 0
        elif field == "delivery_notes":
            good = isinstance(value, str)
        else:
            good = isinstance(value, str) and bool(value.strip())
        if not good:
            problem("Invalid intake" if creating else "Invalid correction")


@app.post("/intakes", status_code=201)
def submit(payload: dict = Body(...), x_user_id: str = Header(...)):
    check_values(payload, creating=True)
    number = registry.add(x_user_id, payload)
    events.info("created intake %d", number)
    return {"intake_id": number, "status": "pending"}


@app.get("/intakes/{intake_id}")
def retrieve(intake_id: int, x_user_id: str = Header(...)):
    entry = registry.belonging_to(intake_id, x_user_id)
    events.info("retrieved intake %d", intake_id)
    result = {"intake_id": intake_id, "status": entry.status}
    for field in REQUIRED:
        result[field] = entry.values[field]
    return result


@app.patch("/intakes/{intake_id}")
def revise(
    intake_id: int, payload: dict = Body(...), x_user_id: str = Header(...)
):
    entry = registry.belonging_to(intake_id, x_user_id)
    check_values(payload, creating=False)
    entry.values.update(payload)
    events.info("revised intake %d", intake_id)
    result = {"intake_id": intake_id}
    for field in CORRECTABLE:
        result[field] = entry.values[field]
    return result


@app.post("/intakes/{intake_id}/estimate")
def calculate(
    intake_id: int, payload: dict = Body(...), x_user_id: str = Header(...)
):
    entry = registry.belonging_to(intake_id, x_user_id)
    if set(payload) != {"service"} or payload["service"] not in {"pantry", "delivery"}:
        problem("Invalid service")
    size = entry.values["household_size"]
    eligible = entry.values["monthly_income"] <= size * 900
    events.info("calculated estimate for intake %d", intake_id)
    return {
        "intake_id": intake_id,
        "service": payload["service"],
        "eligible": eligible,
        "weekly_boxes": (1 if size <= 2 else 2) if eligible else 0,
    }


@app.get("/admin/intakes/count")
def count():
    events.info("counted intakes")
    return {"count": len(registry.entries)}
