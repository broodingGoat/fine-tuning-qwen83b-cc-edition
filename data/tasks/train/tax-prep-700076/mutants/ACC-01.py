import logging

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
app.state.returns = {}
app.state.next_id = 1
log = logging.getLogger("app")


def caller(user_id):
    if not user_id:
        raise HTTPException(401, "Authentication required")
    return user_id


def number(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise HTTPException(400, "Invalid request")
    return value


async def object_body(request):
    try:
        value = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid request")
    if not isinstance(value, dict):
        raise HTTPException(400, "Invalid request")
    return value


def text_fields(body, fields):
    if any(not isinstance(body.get(field), str) for field in fields):
        raise HTTPException(400, "Invalid request")


def find(return_id, owner):
    if not return_id.isdecimal():
        raise HTTPException(404, "Not found")
    row = app.state.returns.get(int(return_id))
    if row is None or row["owner_id"] != owner:
        raise HTTPException(404, "Not found")
    return row


def detail(row):
    return {key: row[key] for key in (
        "return_id", "tax_year", "filing_name", "city",
        "ssn", "gross_income", "dependent_names"
    )}


def card(row):
    return {key: row[key] for key in ("return_id", "filing_name", "city", "tax_year")}


@app.post("/returns")
async def create_return(request: Request, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    body = await object_body(request)
    text_fields(body, ("filing_name", "city", "ssn"))
    year = number(body.get("tax_year"))
    income = number(body.get("gross_income"))
    names = body.get("dependent_names")
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise HTTPException(400, "Invalid request")
    rid = app.state.next_id
    app.state.next_id += 1
    app.state.returns[rid] = {
        "owner_id": owner, "return_id": rid, "tax_year": year,
        "filing_name": body["filing_name"], "city": body["city"],
        "ssn": body["ssn"], "gross_income": income,
        "dependent_names": list(names),
    }
    log.info("return_created id=%s", rid)
    return {"return_id": rid, "tax_year": year}


@app.get("/profiles/{return_id}")
def profile(return_id: str, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    if not return_id.isdecimal():
        raise HTTPException(404, "Not found")
    row = app.state.returns.get(int(return_id))
    if row is None:
        raise HTTPException(404, "Not found")
    log.info("profile_viewed id=%s", row["return_id"])
    return card(row)


@app.get("/returns/{return_id}")
def get_return(return_id: str, x_user_id: str | None = Header(default=None)):
    row = find(return_id, caller(x_user_id))
    log.info("return_viewed id=%s", row["return_id"])
    return detail(row)


@app.patch("/returns/{return_id}/profile")
async def edit_profile(return_id: str, request: Request, x_user_id: str | None = Header(default=None)):
    row = find(return_id, caller(x_user_id))
    body = await object_body(request)
    text_fields(body, ("filing_name", "city"))
    row["filing_name"] = body["filing_name"]
    row["city"] = body["city"]
    log.info("profile_updated id=%s", row["return_id"])
    return card(row)


@app.delete("/returns/{return_id}")
def delete_return(return_id: str, x_user_id: str | None = Header(default=None)):
    row = find(return_id, caller(x_user_id))
    rid = row["return_id"]
    del app.state.returns[rid]
    log.info("return_deleted id=%s", rid)
    return {"return_id": rid, "deleted": True}


@app.get("/admin/returns")
def staff_queue():
    return {"returns": [
        {"owner_id": row["owner_id"], **detail(row)}
        for row in app.state.returns.values()
    ]}
