import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
returns = {}
next_id = 1


class IncomeEntry(BaseModel):
    employer_name: str
    employer_tax_id: str
    wage_amount: float


class Dependent(BaseModel):
    dependent_name: str
    dependent_birth_date: str


class Intake(BaseModel):
    tax_year: int
    taxpayer_name: str
    taxpayer_ssn: str
    filing_city: str
    refund_contact_email: str
    preparer_callback_phone: str
    income_entries: list[IncomeEntry]
    dependents: list[Dependent]
    preparer_note: str


class NoteEdit(BaseModel):
    preparer_note: str


class ExportRequest(BaseModel):
    return_ids: list[int]


EXPORT_FIELDS = (
    "return_id", "tax_year", "taxpayer_name", "taxpayer_ssn",
    "filing_city", "refund_contact_email", "preparer_callback_phone",
    "income_entries", "dependents", "preparer_note",
)


def owned(return_id, user_id):
    row = returns.get(return_id)
    if row is None or row["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Return not found")
    return row


def summary(row):
    return {
        "return_id": row["return_id"],
        "tax_year": row["tax_year"],
        "taxpayer_name": row["taxpayer_name"],
        "filing_city": row["filing_city"],
        "total_wages": sum(e["wage_amount"] for e in row["income_entries"]),
        "dependent_count": len(row["dependents"]),
    }


def export_row(row):
    return {field: row[field] for field in EXPORT_FIELDS}


@app.post("/returns")
def create_return(data: Intake, x_user_id: str = Header(...)):
    global next_id
    return_id = next_id
    next_id += 1
    row = data.dict()
    row.update(return_id=return_id, owner_id=x_user_id)
    returns[return_id] = row
    log.info("Created intake return %s", return_id)
    return summary(row)


@app.post("/returns/bulk-export")
def bulk_export(request: ExportRequest, x_user_id: str = Header(...)):
    selected = []
    for return_id in request.return_ids:
        row = returns.get(return_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Return not found")
        selected.append(row)
    log.info("Exported %s intake returns", len(selected))
    return {"returns": [export_row(row) for row in selected]}


@app.get("/returns/{return_id}")
def get_return(return_id: int, x_user_id: str = Header(...)):
    row = owned(return_id, x_user_id)
    log.info("Viewed intake return %s", return_id)
    return summary(row)


@app.patch("/returns/{return_id}")
def edit_return(return_id: int, change: NoteEdit, x_user_id: str = Header(...)):
    row = owned(return_id, x_user_id)
    row["preparer_note"] = change.preparer_note
    log.info("Updated intake return %s", return_id)
    return summary(row)
