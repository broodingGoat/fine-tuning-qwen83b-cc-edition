import logging

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class CaseFields(BaseModel):
    customer_name: str
    customer_email: str
    contact_phone: str
    transaction_reference: str
    amount: float
    past_screening_results: list[str]
    screening_note: str


class SeedFields(CaseFields):
    owner_id: str


class Review(BaseModel):
    screening_note: str
    past_screening_results: list[str]


class CaseStore:
    def __init__(self):
        self.rows = {}
        self.sequence = 0

    def insert(self, owner, fields):
        self.sequence += 1
        row = fields.model_dump()
        row["owner_id"] = owner
        row["case_id"] = self.sequence
        self.rows[self.sequence] = row
        events.info("created case %d", self.sequence)
        return {"case_id": self.sequence}

    def find_for(self, case_id, owner):
        row = self.rows.get(case_id)
        if row is None or row["owner_id"] != owner:
            raise HTTPException(404, "Case not found")
        return row


store = CaseStore()


def current_analyst(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(401, "Analyst required")
    return x_user_id


@app.post("/admin/cases")
def seed_case(payload: SeedFields):
    fields = CaseFields.model_validate(payload.model_dump(exclude={"owner_id"}))
    return store.insert(payload.owner_id, fields)


@app.get("/admin/cases")
def inventory():
    return {"cases": [row.copy() for row in store.rows.values()]}


@app.post("/cases")
def open_case(payload: CaseFields, owner: str = Depends(current_analyst)):
    return store.insert(owner, payload)


@app.get("/cases")
def my_cases(owner: str = Depends(current_analyst)):
    columns = ("case_id", "customer_name", "transaction_reference", "amount")
    return {
        "cases": [
            {key: row[key] for key in columns}
            for row in store.rows.values()
            if row["owner_id"] == owner
        ]
    }


@app.get("/cases/{case_id}")
def case_detail(case_id: int, owner: str = Depends(current_analyst)):
    events.info("viewed case %d", case_id)
    return store.find_for(case_id, owner).copy()


@app.patch("/cases/{case_id}")
def revise_case(
    case_id: int, payload: Review, owner: str = Depends(current_analyst)
):
    row = store.find_for(case_id, owner)
    row["screening_note"] = payload.screening_note
    row["past_screening_results"] = payload.past_screening_results.copy()
    events.info("revised case %d", case_id)
    return row.copy()


@app.get("/cases/{case_id}/screenings")
def screening_history(case_id: int, owner: str = Depends(current_analyst)):
    row = store.find_for(case_id, owner)
    events.info("viewed screenings for case %d", case_id)
    return {"past_screening_results": row["past_screening_results"].copy()}


@app.delete("/cases/{case_id}")
def remove_case(case_id: int, owner: str = Depends(current_analyst)):
    store.find_for(case_id, owner)
    store.rows.pop(case_id)
    events.info("removed case %d", case_id)
    return {"deleted": True}
