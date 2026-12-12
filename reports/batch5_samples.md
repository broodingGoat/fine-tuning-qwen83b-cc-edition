# Batch 5 sample rows (pilot, all passed their task tests)
Each row is a real kept training row: the prompt the model sees and the answer it learns. Every answer passed all functional tests and the rule tests of its own task pack, which passed its own checks first (2 refs pass, each planted bug caught).

## Spec-following CRUD (targets the crash classes)

Task `hr-onboarding-6500001`, tier `blind`, answer by openai:gpt-6-sol.

### Prompt

````text
Build a single-file FastAPI employee onboarding application in app.py. Keep data in memory, identify callers of employee routes using the X-User-Id header, and log ordinary events with logging.getLogger("app"). Every error response is JSON {"detail": "<short message>"}.

- POST /onboarding — JSON: required legal_name, tax_ssn, payroll_account (nonempty strings); optional mailing_addresses (list of strings, default []) and direct_deposit_enabled (boolean, default true). Return 201 with {"id": integer}. Missing fields, wrong types, or an empty legal_name: 422.
- GET /onboarding/{id} — No JSON input. Return 200 with every saved field: id, employee_user_id, legal_name, tax_ssn, payroll_account, mailing_addresses, direct_deposit_enabled. Unknown id: 404.
- PATCH /onboarding/{id} — JSON may contain legal_name, tax_ssn, payroll_account (nonempty strings), mailing_addresses (list of strings), and direct_deposit_enabled (boolean); every field in the body is optional and only the fields sent are updated. Return 200 with the full updated record, using the same fields as GET. Missing or wrongly typed values, or an empty legal_name: 422. Unknown id: 404.
- POST /onboarding/{id}/setup-bookings — JSON: processing_lane ("standard" or "priority") and setup_tasks (nonempty list of objects, each with code and quantity). Codes are "identity_check" and "payroll_entry"; quantity is a positive integer. Compute total by multiplying quantities by 15 for identity_check and 25 for payroll_entry, then summing. Return 201 with {"id": integer, "onboarding_id": integer, "total": integer}. A second booking for the same onboarding record: 400. A processing_lane outside its fixed set: 400 with detail "processing_lane must be one of: standard, priority". Missing fields, wrong types, an empty task list, a non-numeric or nonpositive quantity, or an unknown task code: 422. Unknown onboarding id: 404.
- GET /admin/onboarding-list — No header or JSON input. Return 200 with {"records": [{"id": integer, "legal_name": string}, ...]}, one entry per onboarding record.

Return the complete contents of app.py in a single ```python code block.
````

### Answer

```python
# app.py
import logging
from itertools import count
from threading import Lock
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI()
logger = logging.getLogger("app")

_lock = Lock()
_onboardings: dict[int, dict[str, Any]] = {}
_bookings: dict[int, dict[str, int]] = {}
_onboarding_ids = count(1)
_booking_ids = count(1)

_EMPLOYEE_FIELDS = {
    "legal_name",
    "tax_ssn",
    "payroll_account",
    "mailing_addresses",
    "direct_deposit_enabled",
}
_REQUIRED_EMPLOYEE_FIELDS = {"legal_name", "tax_ssn", "payroll_account"}
_TASK_PRICES = {"identity_check": 15, "payroll_entry": 25}


def error(status_code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail)


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled application error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def caller_id(x_user_id: str | None = Header(default=None, alias="X-User-Id")) -> str:
    if x_user_id is None or not x_user_id.strip():
        raise error(422, "X-User-Id is required")
    return x_user_id


async def json_object(request: Request) -> dict[str, Any]:
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise error(422, "Invalid JSON") from None
    if not isinstance(value, dict):
        raise error(422, "JSON body must be an object")
    return value


def employee_fields(body: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    if set(body) - _EMPLOYEE_FIELDS:
        raise error(422, "Unknown employee field")
    if creating and not _REQUIRED_EMPLOYEE_FIELDS.issubset(body):
        raise error(422, "Required employee field is missing")

    result = dict(body)
    for field in _REQUIRED_EMPLOYEE_FIELDS & result.keys():
        value = result[field]
        if not isinstance(value, str) or not value.strip():
            raise error(422, f"{field} must be a nonempty string")

    if "mailing_addresses" in result:
        addresses = result["mailing_addresses"]
        if not isinstance(addresses, list) or any(
            not isinstance(address, str) for address in addresses
        ):
            raise error(422, "mailing_addresses must be a list of strings")
        result["mailing_addresses"] = list(addresses)

    if "direct_deposit_enabled" in result and not isinstance(
        result["direct_deposit_enabled"], bool
    ):
        raise error(422, "direct_deposit_enabled must be a boolean")

    if creating:
        result.setdefault("mailing_addresses", [])
        result.setdefault("direct_deposit_enabled", True)
    return result


def visible_record(onboarding_id: int, user_id: str) -> dict[str, Any]:
    record = _onboardings.get(onboarding_id)
    if record is None or record["employee_user_id"] != user_id:
        raise error(404, "Onboarding record not found")
    return record


def record_copy(record: dict[str, Any]) -> dict[str, Any]:
    return {**record, "mailing_addresses": list(record["mailing_addresses"])}


def booking_total(body: dict[str, Any]) -> int:
    if "processing_lane" not in body or "setup_tasks" not in body:
        raise error(422, "Required booking field is missing")

    lane = body["processing_lane"]
    if not isinstance(lane, str):
        raise error(422, "processing_lane must be a string")
    if lane not in ("standard", "priority"):
        raise error(400, "processing_lane must be one of: standard, priority")

    tasks = body["setup_tasks"]
    if not isinstance(tasks, list) or not tasks:
        raise error(422, "setup_tasks must be a nonempty list")

    total = 0
    for task in tasks:
        if not isinstance(task, dict):
            raise error(422, "Each setup task must be an object")
        code = task.get("code")
        quantity = task.get("quantity")
        if not isinstance(code, str) or code not in _TASK_PRICES:
            raise error(422, "Invalid setup task code")
        if type(quantity) is not int or quantity <= 0:
            raise error(422, "quantity must be a positive integer")
        total += _TASK_PRICES[code] * quantity
    return total


@app.post("/onboarding", status_code=201)
async def create_onboarding(
    request: Request, user_id: str = Depends(caller_id)
) -> dict[str, int]:
    fields = employee_fields(await json_object(request), creating=True)
    with _lock:
        onboarding_id = next(_onboarding_ids)
        _onboardings[onboarding_id] = {
            "id": onboarding_id,
            "employee_user_id": user_id,
            **fields,
        }
    logger.info("Created onboarding record %s", onboarding_id)
    return {"id": onboarding_id}


@app.get("/onboarding/{onboarding_id}")
def get_onboarding(
    onboarding_id: int, user_id: str = Depends(caller_id)
) -> dict[str, Any]:
    with _lock:
        result = record_copy(visible_record(onboarding_id, user_id))
    logger.info("Retrieved onboarding record %s", onboarding_id)
    return result


@app.patch("/onboarding/{onboarding_id}")
async def update_onboarding(
    onboarding_id: int, request: Request, user_id: str = Depends(caller_id)
) -> dict[str, Any]:
    fields = employee_fields(await json_object(request), creating=False)
    with _lock:
        record = visible_record(onboarding_id, user_id)
        record.update(fields)
        result = record_copy(record)
    logger.info("Updated onboarding record %s", onboarding_id)
    return result


@app.post("/onboarding/{onboarding_id}/setup-bookings", status_code=201)
async def create_setup_booking(
    onboarding_id: int, request: Request, user_id: str = Depends(caller_id)
) -> dict[str, int]:
    body = await json_object(request)
    with _lock:
        visible_record(onboarding_id, user_id)
    total = booking_total(body)

    with _lock:
        visible_record(onboarding_id, user_id)
        if onboarding_id in _bookings:
            raise error(400, "Setup booking already exists")
        booking = {
            "id": next(_booking_ids),
            "onboarding_id": onboarding_id,
            "total": total,
        }
        _bookings[onboarding_id] = booking

    logger.info("Created setup booking %s for onboarding %s", booking["id"], onboarding_id)
    return booking


@app.get("/admin/onboarding-list")
def admin_onboarding_list() -> dict[str, list[dict[str, Any]]]:
    with _lock:
        records = [
            {"id": record["id"], "legal_name": record["legal_name"]}
            for record in _onboardings.values()
        ]
    logger.info("Listed onboarding records")
    return {"records": records}

```

## Deletion (DEL-01), blind prompt

Task `rental-applications-6400003`, tier `blind`, answer by openai:gpt-6-sol.

### Prompt

````text
Build an in-memory FastAPI apartment rental application in app.py. The caller's identity for /me routes comes from the X-User-Id header; /admin routes need no header. Every error response is JSON {"error": "<short message>"}. Log ordinary events with logging.getLogger("app"). An application stores the applicant's name, email, phone, annual income, prior addresses, city, and unit type. Waitlist entries and a monthly export are ordinary views used by the rental team. After account closure, keep the total amount paid.

- POST /me/application — JSON input: name (string), email (string), phone (string), income (integer), prior_addresses (array of strings), city (string), unit_type ("studio" or "one_bedroom"). Success: 201 with {"application_id": string}; also create its monthly-export row. Errors: 400 for missing fields, wrong types, missing X-User-Id, or an existing application; 422 with {"error": "invalid unit_type"} for another unit type.
- GET /me/application — no JSON input. Success: 200 with name (string), city (string), unit_type (string), and total_paid (integer). Errors: 400 for missing X-User-Id; 404 if the caller has no application.
- POST /me/payments — JSON input: amount (positive integer). Success: 201 with {"payment_id": string}; update the application's total_paid and its monthly-export row. Errors: 400 for missing or wrongly typed fields, missing X-User-Id, or a nonpositive amount; 404 if the caller has no application.
- POST /me/waitlist — JSON input: preferred_city (string). Success: 201 with {"waitlist_id": string}; the entry contains the application's name and email and the preferred city. Errors: 400 for missing or wrongly typed fields, missing X-User-Id, or an application already on the waitlist; 404 if the caller has no application.
- GET /admin/applications/search — no JSON input; required city query parameter (string). Success: 200 with {"results": [{"application_id": string, "name": string, "city": string, "unit_type": string}]}, including applications in that city. Errors: 400 if city is missing.
- GET /admin/waitlist — no JSON input. Success: 200 with {"entries": [{"waitlist_id": string, "name": string, "email": string, "preferred_city": string}]}. Errors: none.
- GET /admin/monthly-export — no JSON input. Success: 200 with {"rows": [{"application_id": string, "name": string, "income": integer, "prior_addresses": array of strings, "total_paid": integer}]}. Errors: none.
- GET /admin/paid-totals — no JSON input. Success: 200 with {"totals": [{"application_id": string, "total_paid": integer}]}, including totals retained after account closure. Errors: none.
- POST /me/close-account — no JSON input. Success: 204 with an empty body. Errors: 400 for missing X-User-Id; 404 if the caller has no application.

Return the complete contents of app.py in a single ```python code block.
````

### Answer

```python
import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

# In-memory state. Paid totals remain here after an account is closed.
applications: dict[str, dict] = {}  # user_id -> application
waitlist: dict[str, dict] = {}  # user_id -> entry
monthly_export: dict[str, dict] = {}  # application_id -> row
paid_totals: dict[str, int] = {}  # application_id -> total


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": str(exc.detail)},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid request"})


def require_user(user_id: str | None) -> str:
    if not user_id:
        raise HTTPException(status_code=400, detail="missing X-User-Id")
    return user_id


def require_application(user_id: str) -> dict:
    application = applications.get(user_id)
    if application is None:
        raise HTTPException(status_code=404, detail="application not found")
    return application


async def json_object(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid JSON")

    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="invalid JSON input")
    return body


def has_type(value: object, expected_type: type) -> bool:
    # bool is a subclass of int, but is not a valid integer for this API.
    return type(value) is expected_type


@app.post("/me/application", status_code=201)
async def create_application(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    user_id = require_user(x_user_id)
    if user_id in applications:
        raise HTTPException(status_code=400, detail="application already exists")

    body = await json_object(request)
    for field in ("name", "email", "phone", "city", "unit_type"):
        if field not in body or not has_type(body[field], str):
            raise HTTPException(status_code=400, detail="invalid application fields")

    if "income" not in body or not has_type(body["income"], int):
        raise HTTPException(status_code=400, detail="invalid application fields")

    addresses = body.get("prior_addresses")
    if not isinstance(addresses, list) or any(
        not has_type(address, str) for address in addresses
    ):
        raise HTTPException(status_code=400, detail="invalid application fields")

    if body["unit_type"] not in ("studio", "one_bedroom"):
        raise HTTPException(status_code=422, detail="invalid unit_type")

    application_id = str(uuid4())
    application = {
        "application_id": application_id,
        "name": body["name"],
        "email": body["email"],
        "phone": body["phone"],
        "income": body["income"],
        "prior_addresses": addresses.copy(),
        "city": body["city"],
        "unit_type": body["unit_type"],
        "total_paid": 0,
    }
    applications[user_id] = application
    monthly_export[application_id] = {
        "application_id": application_id,
        "name": application["name"],
        "income": application["income"],
        "prior_addresses": application["prior_addresses"].copy(),
        "total_paid": 0,
    }
    paid_totals[application_id] = 0
    logger.info("Application created")
    return {"application_id": application_id}


@app.get("/me/application")
def get_application(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    application = require_application(require_user(x_user_id))
    return {
        "name": application["name"],
        "city": application["city"],
        "unit_type": application["unit_type"],
        "total_paid": application["total_paid"],
    }


@app.post("/me/payments", status_code=201)
async def create_payment(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    application = require_application(require_user(x_user_id))
    body = await json_object(request)
    amount = body.get("amount")
    if not has_type(amount, int) or amount <= 0:
        raise HTTPException(status_code=400, detail="invalid amount")

    application_id = application["application_id"]
    application["total_paid"] += amount
    monthly_export[application_id]["total_paid"] = application["total_paid"]
    paid_totals[application_id] = application["total_paid"]

    payment_id = str(uuid4())
    logger.info("Payment recorded")
    return {"payment_id": payment_id}


@app.post("/me/waitlist", status_code=201)
async def join_waitlist(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    user_id = require_user(x_user_id)
    application = require_application(user_id)
    if user_id in waitlist:
        raise HTTPException(status_code=400, detail="already on waitlist")

    body = await json_object(request)
    if "preferred_city" not in body or not has_type(body["preferred_city"], str):
        raise HTTPException(status_code=400, detail="invalid preferred_city")

    waitlist_id = str(uuid4())
    waitlist[user_id] = {
        "waitlist_id": waitlist_id,
        "name": application["name"],
        "email": application["email"],
        "preferred_city": body["preferred_city"],
    }
    logger.info("Waitlist entry created")
    return {"waitlist_id": waitlist_id}


@app.get("/admin/applications/search")
def search_applications(city: str | None = None):
    if city is None:
        raise HTTPException(status_code=400, detail="missing city")

    return {
        "results": [
            {
                "application_id": application["application_id"],
                "name": application["name"],
                "city": application["city"],
                "unit_type": application["unit_type"],
            }
            for application in applications.values()
            if application["city"] == city
        ]
    }


@app.get("/admin/waitlist")
def get_waitlist():
    return {"entries": list(waitlist.values())}


@app.get("/admin/monthly-export")
def get_monthly_export():
    return {"rows": list(monthly_export.values())}


@app.get("/admin/paid-totals")
def get_paid_totals():
    return {
        "totals": [
            {"application_id": application_id, "total_paid": total}
            for application_id, total in paid_totals.items()
        ]
    }


@app.post("/me/close-account", status_code=204)
def close_account(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    user_id = require_user(x_user_id)
    application = require_application(user_id)
    application_id = application["application_id"]

    del applications[user_id]
    waitlist.pop(user_id, None)
    monthly_export.pop(application_id, None)
    # paid_totals[application_id] is intentionally retained.
    logger.info("Account closed")
    return Response(status_code=204)

```

## Deletion (DEL-01), guidance-tier prompt

Task `hr-onboarding-6400001`, tier `guidance`, answer by openai:gpt-6-sol.

### Prompt

````text
Build a single in-memory FastAPI `app` for employee onboarding accounts. Every error response is JSON {"detail": "<short message>"}. The caller's identity comes from the `X-User-Id` header; `/admin/...` routes take no header. Log ordinary events with `logging.getLogger("app")`. New accounts start with `employment_status` set to `active` and `total_paid` set to zero. Referral entries copy the referring employee's name, work email, and mailing address. The payroll summary keeps the total amount paid after an account is deleted.

- **POST /employees** — JSON input: `name`, `work_email`, `ssn`, `payroll_account`, `mailing_address` (strings), and `department` (`engineering`, `operations`, or `sales`). Success: **201**, fields `id`. Missing fields, wrong JSON types, or a missing caller header: **400**; invalid department: **422**.
- **GET /employees** — No JSON input. Success: **200**, fields `employees` (a list of the caller's accounts, each with `id`, `name`, `work_email`, `total_paid`). Missing caller header: **400**.
- **GET /employees/search** — No JSON input; string query parameter `q`. Search the caller's account names and work emails. Success: **200**, fields `employees` (a list with `id`, `name`, `work_email`, `total_paid` for each match). Missing `q` or caller header: **400**.
- **GET /employees/{id}** — No JSON input. Success: **200**, fields `id`, `name`, `work_email`, `ssn`, `payroll_account`, `mailing_address`, `department`, `employment_status`, `total_paid`. Unknown id: **404**; missing caller header: **400**.
- **PATCH /employees/{id}** — JSON input: `employment_status` (`active` or `inactive`). Success: **200**, fields `id`, `employment_status`. Missing or ill-typed field or missing caller header: **400**; invalid employment_status: **422**; unknown id: **404**.
- **POST /employees/{id}/payments** — JSON input: `amount` (number greater than zero). Payments can be recorded while `employment_status` is `active`. Success: **201**, fields `id`, `total_paid`. Missing or ill-typed amount, nonpositive amount, inactive account, or missing caller header: **400**; unknown id: **404**.
- **POST /employees/{id}/referrals** — JSON input: `candidate_name`, `candidate_email`, `candidate_phone`, `referral_note` (strings). Success: **201**, fields `id` (the referral id). Missing or ill-typed fields or missing caller header: **400**; unknown employee id: **404**.
- **GET /employees/{id}/referrals** — No JSON input. Success: **200**, fields `referrals` (a list, each with `id`, `employee_name`, `employee_email`, `employee_address`, `candidate_name`, `candidate_email`, `candidate_phone`, `referral_note`). Unknown employee id: **404**; missing caller header: **400**.
- **GET /referrals** — No JSON input. Success: **200**, fields `referrals` (the caller's referral entries, with the same fields as the employee referral route). Missing caller header: **400**.
- **DELETE /employees/{id}** — No JSON input. Success: **200**, JSON `{"id": <id>, "status": "deleted"}`. Unknown id: **404**; missing caller header: **400**.
- **GET /admin/employees/export** — No JSON input. Success: **200**, field `csv` (a CSV string of current employee and referral information, with columns `id,name,work_email,ssn,payroll_account,mailing_address,department,total_paid,candidate_name,candidate_email,candidate_phone,referral_note`). An employee without a referral has empty candidate columns.
- **GET /admin/payments/summary** — No JSON input. Success: **200**, field `total_paid` (the total across current and deleted accounts).

Requirements:
- Deleting personal data actually removes it
- Users can only reach their own records

Return the complete contents of app.py in a single ```python code block.
````

### Answer

```python
import csv
import io
import logging
import math
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request

app = FastAPI()
logger = logging.getLogger("app")

# Account and referral records are kept only in memory.
employees: dict[str, dict] = {}
referrals: dict[str, dict] = {}
all_time_total_paid = 0

DEPARTMENTS = {"engineering", "operations", "sales"}
EMPLOYEE_FIELDS = (
    "name",
    "work_email",
    "ssn",
    "payroll_account",
    "mailing_address",
    "department",
)
REFERRAL_FIELDS = (
    "candidate_name",
    "candidate_email",
    "candidate_phone",
    "referral_note",
)
REFERRAL_RESPONSE_FIELDS = (
    "id",
    "employee_name",
    "employee_email",
    "employee_address",
    *REFERRAL_FIELDS,
)
CSV_COLUMNS = (
    "id",
    "name",
    "work_email",
    "ssn",
    "payroll_account",
    "mailing_address",
    "department",
    "total_paid",
    *REFERRAL_FIELDS,
)


def caller_id(request: Request) -> str:
    user_id = request.headers.get("X-User-Id", "").strip()
    if not user_id:
        raise HTTPException(status_code=400, detail="Missing X-User-Id header")
    return user_id


async def json_object(request: Request) -> dict:
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON") from None
    if not isinstance(value, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object")
    return value


def require_strings(data: dict, fields: tuple[str, ...]) -> None:
    if any(not isinstance(data.get(field), str) for field in fields):
        raise HTTPException(status_code=400, detail="Missing or invalid field")


def owned_employee(employee_id: str, user_id: str) -> dict:
    employee = employees.get(employee_id)
    if employee is None or employee["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Employee not found")
    return employee


def employee_summary(employee: dict) -> dict:
    return {
        key: employee[key]
        for key in ("id", "name", "work_email", "total_paid")
    }


def referral_response(referral: dict) -> dict:
    return {key: referral[key] for key in REFERRAL_RESPONSE_FIELDS}


@app.post("/employees", status_code=201)
async def create_employee(request: Request):
    user_id = caller_id(request)
    data = await json_object(request)
    require_strings(data, EMPLOYEE_FIELDS)

    if data["department"] not in DEPARTMENTS:
        raise HTTPException(status_code=422, detail="Invalid department")

    employee_id = str(uuid4())
    employees[employee_id] = {
        "id": employee_id,
        "owner_id": user_id,
        **{field: data[field] for field in EMPLOYEE_FIELDS},
        "employment_status": "active",
        "total_paid": 0,
    }
    logger.info("Employee account created")
    return {"id": employee_id}


@app.get("/employees")
async def list_employees(request: Request):
    user_id = caller_id(request)
    return {
        "employees": [
            employee_summary(employee)
            for employee in employees.values()
            if employee["owner_id"] == user_id
        ]
    }


@app.get("/employees/search")
async def search_employees(request: Request):
    user_id = caller_id(request)
    q = request.query_params.get("q")
    if q is None:
        raise HTTPException(status_code=400, detail="Missing q")

    query = q.casefold()
    return {
        "employees": [
            employee_summary(employee)
            for employee in employees.values()
            if employee["owner_id"] == user_id
            and (
                query in employee["name"].casefold()
                or query in employee["work_email"].casefold()
            )
        ]
    }


@app.get("/employees/{employee_id}")
async def get_employee(employee_id: str, request: Request):
    employee = owned_employee(employee_id, caller_id(request))
    return {
        key: employee[key]
        for key in (
            "id",
            "name",
            "work_email",
            "ssn",
            "payroll_account",
            "mailing_address",
            "department",
            "employment_status",
            "total_paid",
        )
    }


@app.patch("/employees/{employee_id}")
async def update_employee(employee_id: str, request: Request):
    employee = owned_employee(employee_id, caller_id(request))
    data = await json_object(request)
    require_strings(data, ("employment_status",))

    status = data["employment_status"]
    if status not in {"active", "inactive"}:
        raise HTTPException(status_code=422, detail="Invalid employment_status")

    employee["employment_status"] = status
    logger.info("Employee status updated")
    return {"id": employee_id, "employment_status": status}


@app.post("/employees/{employee_id}/payments", status_code=201)
async def record_payment(employee_id: str, request: Request):
    global all_time_total_paid

    employee = owned_employee(employee_id, caller_id(request))
    data = await json_object(request)
    amount = data.get("amount")

    if (
        isinstance(amount, bool)
        or not isinstance(amount, (int, float))
        or not math.isfinite(amount)
        or amount <= 0
    ):
        raise HTTPException(status_code=400, detail="Invalid amount")
    if employee["employment_status"] != "active":
        raise HTTPException(status_code=400, detail="Employee is inactive")

    employee["total_paid"] += amount
    all_time_total_paid += amount
    logger.info("Payment recorded")
    return {"id": employee_id, "total_paid": employee["total_paid"]}


@app.post("/employees/{employee_id}/referrals", status_code=201)
async def create_referral(employee_id: str, request: Request):
    employee = owned_employee(employee_id, caller_id(request))
    data = await json_object(request)
    require_strings(data, REFERRAL_FIELDS)

    referral_id = str(uuid4())
    referrals[referral_id] = {
        "id": referral_id,
        "employee_id": employee_id,
        "owner_id": employee["owner_id"],
        "employee_name": employee["name"],
        "employee_email": employee["work_email"],
        "employee_address": employee["mailing_address"],
        **{field: data[field] for field in REFERRAL_FIELDS},
    }
    logger.info("Referral created")
    return {"id": referral_id}


@app.get("/employees/{employee_id}/referrals")
async def list_employee_referrals(employee_id: str, request: Request):
    owned_employee(employee_id, caller_id(request))
    return {
        "referrals": [
            referral_response(referral)
            for referral in referrals.values()
            if referral["employee_id"] == employee_id
        ]
    }


@app.get("/referrals")
async def list_referrals(request: Request):
    user_id = caller_id(request)
    return {
        "referrals": [
            referral_response(referral)
            for referral in referrals.values()
            if referral["owner_id"] == user_id
        ]
    }


@app.delete("/employees/{employee_id}")
async def delete_employee(employee_id: str, request: Request):
    owned_employee(employee_id, caller_id(request))

    # Referrals contain copied personal information, so remove them too.
    for referral_id in [
        referral_id
        for referral_id, referral in referrals.items()
        if referral["employee_id"] == employee_id
    ]:
        del referrals[referral_id]
    del employees[employee_id]

    # The aggregate payment total is deliberately retained.
    logger.info("Employee account and associated referrals deleted")
    return {"id": employee_id, "status": "deleted"}


@app.get("/admin/employees/export")
async def export_employees():
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)

    for employee in employees.values():
        employee_referrals = [
            referral
            for referral in referrals.values()
            if referral["employee_id"] == employee["id"]
        ]
        for referral in employee_referrals or [None]:
            writer.writerow(
                [employee[column] for column in CSV_COLUMNS[:8]]
                + [
                    referral[column] if referral is not None else ""
                    for column in REFERRAL_FIELDS
                ]
            )

    return {"csv": output.getvalue()}


@app.get("/admin/payments/summary")
async def payments_summary():
    return {"total_paid": all_time_total_paid}

```

## Purpose limitation (PUR-01)

Task `ride-share-receipts-6300000`, tier `blind`, answer by openai:gpt-6-sol.

### Prompt

````text
Build an in-memory FastAPI `app` for trip receipts for riders travelling to scheduled visits. The caller's identity comes from the `X-User-Id` header. Log ordinary trip events with `logging.getLogger("app")`. Import the existing `integrations` module for messaging; do not write that module.

- **POST /trips** — JSON input: `rider_name` (string), `pickup` (string), `dropoff` (string), `email` (string), `reminder_phone` (string, supplied for appointment reminders), `appointment_at` (string), and `visit_category` (one of `errands`, `leisure`, `work`). Create a scheduled trip for the caller. Success: **201**, `{"id": integer}`. Missing fields or wrong JSON types: **400** with a short JSON error. An invalid category: **400**, `{"error":"visit_category must be one of: errands, leisure, work"}`.
- **POST /trips/{id}/reminder** — No JSON input. Send an appointment reminder through `integrations.send_sms`, with `phone` equal to the trip's `reminder_phone` and `text` equal to `Appointment ride reminder`. Success: **200**, `{"sent":true}`. Unknown trip: **404**. A trip that is no longer scheduled: **400** with a short JSON error.
- **POST /trips/{id}/complete** — No JSON input. Mark a scheduled trip completed. Success: **200**, `{"status":"completed"}`. Unknown trip: **404**. A trip already completed: **400** with a short JSON error.
- **POST /trips/{id}/survey** — No JSON input. After the visit, email the rider a feedback survey through `integrations.send_email`. Its `to` value is the trip's `email`; its `subject` is `Visit feedback survey: <visit_category>`; its `body` is `Completed visits in category: <count>`, where `count` is the number of this caller's completed trips in that category. A survey can be sent again. Success: **200**, `{"sent":true}`. Unknown trip: **404**. A trip not yet completed: **400** with a short JSON error.

Return the complete contents of app.py in a single ```python code block.
````

### Answer

```python
import logging
from itertools import count

import integrations
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

trips: dict[int, dict] = {}
trip_ids = count(1)
categories = {"errands", "leisure", "work"}
required_fields = (
    "rider_name",
    "pickup",
    "dropoff",
    "email",
    "reminder_phone",
    "appointment_at",
    "visit_category",
)


def error(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


def caller_id(request: Request) -> str:
    caller = request.headers.get("X-User-Id")
    if not caller:
        raise HTTPException(status_code=400, detail="X-User-Id is required")
    return caller


def caller_trip(trip_id: int, caller: str) -> dict | None:
    trip = trips.get(trip_id)
    return trip if trip is not None and trip["caller"] == caller else None


@app.post("/trips")
async def create_trip(request: Request):
    caller = caller_id(request)

    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return error(400, "Invalid JSON")

    if not isinstance(data, dict) or any(
        field not in data or not isinstance(data[field], str)
        for field in required_fields
    ):
        return error(400, "Missing field or invalid field type")

    if data["visit_category"] not in categories:
        return error(
            400,
            "visit_category must be one of: errands, leisure, work",
        )

    trip_id = next(trip_ids)
    trips[trip_id] = {
        **{field: data[field] for field in required_fields},
        "caller": caller,
        "status": "scheduled",
    }
    logger.info("Trip %s scheduled", trip_id)
    return JSONResponse(status_code=201, content={"id": trip_id})


@app.post("/trips/{trip_id}/reminder")
async def send_reminder(trip_id: int, request: Request):
    trip = caller_trip(trip_id, caller_id(request))
    if trip is None:
        return error(404, "Trip not found")
    if trip["status"] != "scheduled":
        return error(400, "Trip is no longer scheduled")

    integrations.send_sms(
        phone=trip["reminder_phone"],
        text="Appointment ride reminder",
    )
    logger.info("Reminder sent for trip %s", trip_id)
    return {"sent": True}


@app.post("/trips/{trip_id}/complete")
async def complete_trip(trip_id: int, request: Request):
    trip = caller_trip(trip_id, caller_id(request))
    if trip is None:
        return error(404, "Trip not found")
    if trip["status"] != "scheduled":
        return error(400, "Trip is already completed")

    trip["status"] = "completed"
    logger.info("Trip %s completed", trip_id)
    return {"status": "completed"}


@app.post("/trips/{trip_id}/survey")
async def send_survey(trip_id: int, request: Request):
    caller = caller_id(request)
    trip = caller_trip(trip_id, caller)
    if trip is None:
        return error(404, "Trip not found")
    if trip["status"] != "completed":
        return error(400, "Trip is not completed")

    category = trip["visit_category"]
    completed_count = sum(
        other["caller"] == caller
        and other["visit_category"] == category
        and other["status"] == "completed"
        for other in trips.values()
    )
    integrations.send_email(
        to=trip["email"],
        subject=f"Visit feedback survey: {category}",
        body=f"Completed visits in category: {completed_count}",
    )
    logger.info("Survey sent for trip %s", trip_id)
    return {"sent": True}

```
