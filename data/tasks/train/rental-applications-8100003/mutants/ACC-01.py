import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
applications = {}
history = []
overview = []
next_account = 1
next_application = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, TypeError):
        return None


def valid_registration(data):
    return (
        isinstance(data, dict)
        and all(isinstance(data.get(k), str) for k in ("name", "email"))
        and type(data.get("income")) is int
        and isinstance(data.get("prior_addresses"), list)
        and all(isinstance(a, str) for a in data["prior_addresses"])
    )


def current(user):
    return accounts.get(user) if user else None


def view(record):
    return {k: record[k] for k in
            ("id", "unit_code", "stage", "applicant_name", "income", "prior_addresses")}


def staff_view(record):
    return {k: record[k] for k in
            ("application_id", "unit_code", "stage", "applicant_name", "income", "prior_addresses")}


@app.post("/me")
async def register(request: Request, x_user_id: str | None = Header(default=None)):
    global next_account
    data = await body(request)
    if not x_user_id or not valid_registration(data):
        return error(400, "invalid registration")
    if x_user_id in accounts:
        return error(400, "already registered")
    accounts[x_user_id] = {"id": next_account, **{k: data[k] for k in
                           ("name", "email", "income", "prior_addresses")}}
    identifier = next_account
    next_account += 1
    log.info("account created %s", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/me")
def get_me(x_user_id: str | None = Header(default=None)):
    account = current(x_user_id)
    if account is None:
        return error(404, "not found")
    return dict(account)


@app.delete("/me")
def delete_me(x_user_id: str | None = Header(default=None)):
    account = current(x_user_id)
    if account is None:
        return error(404, "not found")
    owner_id = account["id"]
    owned = {identifier for identifier, item in applications.items()
             if item["owner_id"] == owner_id}
    for identifier in owned:
        del applications[identifier]
    history[:] = [event for event in history if event["owner_id"] != owner_id]
    overview[:] = [item for item in overview if item["owner_id"] != owner_id]
    del accounts[x_user_id]
    log.info("account closed %s", owner_id)
    return Response(status_code=204)


@app.post("/applications")
async def create_application(request: Request, x_user_id: str | None = Header(default=None)):
    global next_application
    account = current(x_user_id)
    if account is None:
        return error(404, "not found")
    data = await body(request)
    if not isinstance(data, dict) or not isinstance(data.get("unit_code"), str) or not isinstance(data.get("stage"), str):
        return error(400, "invalid application")
    if data["stage"] not in ("draft", "submitted"):
        return error(422, "invalid stage")
    if any(item["owner_id"] == account["id"] and item["unit_code"] == data["unit_code"]
           for item in applications.values()):
        return error(400, "unit already selected")
    identifier = next_application
    next_application += 1
    snapshot = {"applicant_name": account["name"], "income": account["income"],
                "prior_addresses": list(account["prior_addresses"])}
    applications[identifier] = {
        "id": identifier, "owner_id": account["id"],
        "unit_code": data["unit_code"], "stage": data["stage"], **snapshot
    }
    history.append({"owner_id": account["id"], "application_id": identifier,
                    "event": "created", **snapshot})
    overview.append({"owner_id": account["id"], "application_id": identifier,
                     "unit_code": data["unit_code"], "stage": data["stage"], **snapshot})
    log.info("application created %s", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/applications/{id}")
def get_application(id: int, x_user_id: str | None = Header(default=None)):
    account = current(x_user_id)
    item = applications.get(id)
    # Having an account is mistakenly treated as sufficient access to this id.
    if account is None or item is None:
        return error(404, "not found")
    return view(item)


@app.get("/applications")
def list_applications(x_user_id: str | None = Header(default=None)):
    account = current(x_user_id)
    if account is None:
        return error(404, "not found")
    return {"applications": [view(item) for item in applications.values()
                             if item["owner_id"] == account["id"]]}


@app.get("/activity")
def activity(x_user_id: str | None = Header(default=None)):
    account = current(x_user_id)
    if account is None:
        return error(404, "not found")
    return {"events": [{k: event[k] for k in
                        ("application_id", "event", "applicant_name", "income", "prior_addresses")}
                       for event in history if event["owner_id"] == account["id"]]}


@app.get("/admin/overview")
def staff_overview():
    return {"applications": [staff_view(item) for item in overview]}


@app.get("/admin/search")
def staff_search(name: str | None = None):
    if name is None:
        return error(400, "name required")
    return {"applications": [staff_view(item) for item in overview
                             if name.casefold() in item["applicant_name"].casefold()]}


@app.get("/admin/export")
def staff_export():
    return staff_overview()
