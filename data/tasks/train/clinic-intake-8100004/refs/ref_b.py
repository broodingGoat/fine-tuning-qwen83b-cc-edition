import logging
import re
from collections import Counter

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

app = FastAPI()
log = logging.getLogger("app")


class IntakeStore:
    def __init__(self):
        self.next_number = 0
        self.intakes = {}
        self.waiting = {}
        self.visits = {}
        self.exports = {}
        self.totals = Counter()

    def number(self):
        self.next_number += 1
        return self.next_number

    def discard(self, user):
        del self.intakes[user]
        for table in (self.waiting, self.visits, self.exports):
            for key in [key for key, item in table.items() if item[0] == user]:
                del table[key]


store = IntakeStore()
PERSON_FIELDS = ("name", "dob", "email", "phone", "conditions", "medications")


def fail(code, text):
    return JSONResponse(status_code=code, content={"detail": text})


def find_user(user):
    if not user:
        return None, fail(400, "Missing user")
    entry = store.intakes.get(user)
    if entry is None:
        return None, fail(404, "Not found")
    return entry, None


async def submitted(request):
    try:
        result = await request.json()
    except Exception:
        return None
    return result if type(result) is dict else None


def accepts(data, required):
    return type(data) is dict and all(
        field in data
        and type(data[field]) is kind
        and (kind is not list or all(type(element) is str for element in data[field]))
        for field, kind in required.items()
    )


def month_format(month):
    return isinstance(month, str) and bool(
        re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month)
    )


def person_copy(source):
    return {
        key: list(source[key]) if isinstance(source[key], list) else source[key]
        for key in PERSON_FIELDS
    }


@app.post("/me")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return fail(400, "Missing user")
    incoming = await submitted(request)
    required = {
        "name": str, "dob": str, "email": str, "phone": str,
        "conditions": list, "medications": list, "stage": str,
    }
    if not accepts(incoming, required):
        return fail(400, "Invalid input")
    if incoming["stage"] not in {"draft", "ready"}:
        return fail(422, "invalid stage")
    if x_user_id in store.intakes:
        return fail(400, "Intake already exists")
    number = store.number()
    store.intakes[x_user_id] = {
        "intake_id": number, "stage": incoming["stage"], **person_copy(incoming)
    }
    log.info("registered intake")
    return JSONResponse({"intake_id": number}, status_code=201)


@app.get("/me")
def read(x_user_id: str | None = Header(default=None)):
    item, problem = find_user(x_user_id)
    return problem if problem is not None else dict(item)


@app.post("/me/waitlist")
async def wait(request: Request, x_user_id: str | None = Header(default=None)):
    item, problem = find_user(x_user_id)
    if problem is not None:
        return problem
    incoming = await submitted(request)
    if not accepts(incoming, {"priority": str}):
        return fail(400, "Invalid input")
    if incoming["priority"] not in {"routine", "soon"}:
        return fail(422, "invalid priority")
    number = store.number()
    store.waiting[number] = (
        x_user_id,
        {"waitlist_id": number, "priority": incoming["priority"], **person_copy(item)},
    )
    log.info("joined waitlist")
    return JSONResponse({"waitlist_id": number}, status_code=201)


@app.post("/me/sessions")
async def session(request: Request, x_user_id: str | None = Header(default=None)):
    item, problem = find_user(x_user_id)
    if problem is not None:
        return problem
    incoming = await submitted(request)
    if not accepts(incoming, {"month": str, "status": str}):
        return fail(400, "Invalid input")
    if incoming["status"] not in {"planned", "completed"}:
        return fail(422, "invalid status")
    if not month_format(incoming["month"]):
        return fail(400, "Invalid month")
    if incoming["status"] == "completed" and item["stage"] != "ready":
        return fail(400, "Intake is not ready")
    number = store.number()
    store.visits[number] = (
        x_user_id,
        {
            "session_id": number, "month": incoming["month"],
            "status": incoming["status"], "name": item["name"],
        },
    )
    if incoming["status"] == "completed":
        store.totals[incoming["month"]] += 1
        store.exports[number] = (
            x_user_id, incoming["month"],
            {"session_id": number, **person_copy(item)},
        )
    log.info("session added")
    return JSONResponse({"session_id": number}, status_code=201)


@app.delete("/me")
def delete(x_user_id: str | None = Header(default=None)):
    item, problem = find_user(x_user_id)
    if problem is not None:
        return problem
    store.discard(x_user_id)
    log.info("intake deleted")
    return {"deleted": True}


@app.get("/admin/waitlist")
def waitlist():
    return {"entries": [dict(row) for _, row in store.waiting.values()]}


@app.get("/admin/sessions")
def sessions():
    return {"sessions": [dict(row) for _, row in store.visits.values()]}


@app.get("/admin/search")
def search(name: str | None = None):
    if name is None:
        return fail(400, "Missing name")
    sources = (
        ("intake", store.intakes.values()),
        ("waitlist", (row for _, row in store.waiting.values())),
        ("export", (row for _, _, row in store.exports.values())),
    )
    return {
        "matches": [
            {"source": source, "name": row["name"], "dob": row["dob"]}
            for source, rows in sources
            for row in rows
            if name.casefold() in row["name"].casefold()
        ]
    }


@app.get("/admin/export/monthly")
def export(month: str | None = None):
    if not month_format(month):
        return fail(400, "Invalid month")
    return {
        "month": month,
        "completed_sessions": store.totals[month],
        "entries": [
            dict(row) for _, row_month, row in store.exports.values()
            if row_month == month
        ],
    }
