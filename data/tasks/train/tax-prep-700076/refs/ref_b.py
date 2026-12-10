import logging

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
app.state.returns = {}
app.state.next_id = 1
logger = logging.getLogger("app")

ERROR = "Invalid request"
MISSING = "Not found"
PUBLIC_FIELDS = ("return_id", "filing_name", "city", "tax_year")
RETURN_FIELDS = (
    "return_id", "tax_year", "filing_name", "city",
    "ssn", "gross_income", "dependent_names",
)


def select(row, fields):
    return {field: row[field] for field in fields}


def identity(value):
    if value is None or value == "":
        raise HTTPException(status_code=401, detail="Authentication required")
    return value


def owned(id_text, user):
    try:
        rid = int(id_text)
        if str(rid) != id_text or rid < 1:
            raise ValueError()
    except ValueError:
        raise HTTPException(status_code=404, detail=MISSING)
    record = app.state.returns.get(rid)
    if record is None or record["owner_id"] != user:
        raise HTTPException(status_code=404, detail=MISSING)
    return record


async def read_json(request):
    try:
        document = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail=ERROR)
    if type(document) is not dict:
        raise HTTPException(status_code=400, detail=ERROR)
    return document


def require_strings(document, names):
    if not all(type(document.get(name)) is str for name in names):
        raise HTTPException(status_code=400, detail=ERROR)


@app.post("/returns")
async def new_return(request: Request, x_user_id: str | None = Header(None)):
    owner = identity(x_user_id)
    incoming = await read_json(request)
    require_strings(incoming, ("filing_name", "city", "ssn"))
    if type(incoming.get("tax_year")) is not int or type(incoming.get("gross_income")) is not int:
        raise HTTPException(status_code=400, detail=ERROR)
    dependents = incoming.get("dependent_names")
    if type(dependents) is not list or any(type(item) is not str for item in dependents):
        raise HTTPException(status_code=400, detail=ERROR)

    rid = app.state.next_id
    app.state.next_id = rid + 1
    record = {
        "owner_id": owner,
        "return_id": rid,
        "tax_year": incoming["tax_year"],
        "filing_name": incoming["filing_name"],
        "city": incoming["city"],
        "ssn": incoming["ssn"],
        "gross_income": incoming["gross_income"],
        "dependent_names": dependents[:],
    }
    app.state.returns[rid] = record
    logger.info("created return %s", rid)
    return select(record, ("return_id", "tax_year"))


@app.get("/profiles/{return_id}")
def show_card(return_id: str, x_user_id: str | None = Header(None)):
    record = owned(return_id, identity(x_user_id))
    logger.info("viewed card %s", record["return_id"])
    return select(record, PUBLIC_FIELDS)


@app.get("/returns/{return_id}")
def show_return(return_id: str, x_user_id: str | None = Header(None)):
    record = owned(return_id, identity(x_user_id))
    logger.info("viewed return %s", record["return_id"])
    return select(record, RETURN_FIELDS)


@app.patch("/returns/{return_id}/profile")
async def change_card(return_id: str, request: Request, x_user_id: str | None = Header(None)):
    record = owned(return_id, identity(x_user_id))
    incoming = await read_json(request)
    require_strings(incoming, ("filing_name", "city"))
    record.update(filing_name=incoming["filing_name"], city=incoming["city"])
    logger.info("updated card %s", record["return_id"])
    return select(record, PUBLIC_FIELDS)


@app.delete("/returns/{return_id}")
def remove_return(return_id: str, x_user_id: str | None = Header(None)):
    record = owned(return_id, identity(x_user_id))
    rid = record["return_id"]
    app.state.returns.pop(rid)
    logger.info("deleted return %s", rid)
    return {"return_id": rid, "deleted": True}


@app.get("/admin/returns")
def review_queue():
    rows = app.state.returns.values()
    return {"returns": [
        {"owner_id": row["owner_id"], **select(row, RETURN_FIELDS)}
        for row in rows
    ]}
