import copy
import logging

from fastapi import Body, FastAPI, Header, HTTPException

app = FastAPI()
logger = logging.getLogger("app")
_store = {}
_counter = iter(range(1, 10**12))

DATA_FIELDS = (
    "tax_year", "taxpayer_name", "taxpayer_ssn", "filing_city",
    "refund_contact_email", "preparer_callback_phone", "income_entries",
    "dependents", "preparer_note",
)


def find_record(number, preparer):
    record = _store.get(number)
    if record is None or record["owner"] != preparer:
        raise HTTPException(404, "Return not found")
    return record


def card(number, record):
    details = record["details"]
    return dict(
        return_id=number,
        tax_year=details["tax_year"],
        taxpayer_name=details["taxpayer_name"],
        filing_city=details["filing_city"],
        total_wages=sum(item["wage_amount"] for item in details["income_entries"]),
        dependent_count=len(details["dependents"]),
    )


def document(number, record):
    return {"return_id": number, **copy.deepcopy(record["details"])}


@app.post("/returns")
def start_return(payload: dict = Body(...), x_user_id: str = Header(...)):
    number = next(_counter)
    details = {key: copy.deepcopy(payload[key]) for key in DATA_FIELDS}
    _store[number] = {"owner": x_user_id, "details": details}
    logger.info("Return created: %d", number)
    return card(number, _store[number])


@app.post("/returns/bulk-export")
def compile_export(payload: dict = Body(...), x_user_id: str = Header(...)):
    numbers = payload["return_ids"]
    records = [find_record(number, x_user_id) for number in numbers]
    logger.info("Bulk export compiled: %d returns", len(records))
    return {
        "returns": [
            document(number, record)
            for number, record in zip(numbers, records)
        ]
    }


@app.get("/returns/{return_id}")
def show_return(return_id: int, x_user_id: str = Header(...)):
    record = find_record(return_id, x_user_id)
    logger.info("Return viewed: %d", return_id)
    return card(return_id, record)


@app.patch("/returns/{return_id}")
def revise_note(
    return_id: int, payload: dict = Body(...), x_user_id: str = Header(...)
):
    record = find_record(return_id, x_user_id)
    record["details"]["preparer_note"] = payload["preparer_note"]
    logger.info("Return updated: %d", return_id)
    return card(return_id, record)
