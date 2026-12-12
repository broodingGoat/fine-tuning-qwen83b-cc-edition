import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI()
logger = logging.getLogger("app")
ids = count(1)
profiles = {}
mailing = {}
directory = {}
closed_visits = 0

FIELDS = ("name", "email", "phone", "income", "prior_addresses", "stage", "past_visits")


def fail(status, message):
    return JSONResponse(status_code=status, content={"detail": message})


def valid(data):
    if not isinstance(data, dict):
        return False
    if any(key not in data for key in FIELDS):
        return False
    if any(type(data[key]) is not str for key in ("name", "email", "phone", "stage")):
        return False
    if any(type(data[key]) is not int or data[key] < 0 for key in ("income", "past_visits")):
        return False
    if not isinstance(data["prior_addresses"], list):
        return False
    return all(type(address) is str for address in data["prior_addresses"])


async def incoming(request):
    try:
        return await request.json()
    except (ValueError, UnicodeDecodeError):
        return None


def current(user):
    return profiles.get(user)


@app.post("/me/profile")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return fail(422, "missing user")
    data = await incoming(request)
    if not valid(data):
        return fail(422, "invalid input")
    if data["stage"] not in ("draft", "submitted"):
        return fail(422, "invalid stage: " + data["stage"])
    if current(x_user_id) is not None:
        return fail(409, "intake already exists")
    record_id = next(ids)
    row = {"id": record_id, **{field: data[field] for field in FIELDS}}
    profiles[x_user_id] = row
    mailing[record_id] = {"id": record_id, "name": row["name"], "email": row["email"]}
    directory[record_id] = {
        "id": record_id, "name": row["name"],
        "prior_addresses": list(row["prior_addresses"]),
    }
    logger.info("intake created id=%s", record_id)
    return {"id": record_id}


@app.get("/me/profile")
def show(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return fail(422, "missing user")
    row = current(x_user_id)
    if row is None:
        return fail(404, "intake not found")
    logger.info("intake viewed id=%s", row["id"])
    return row.copy()


@app.post("/me/close-account")
def close(x_user_id: str | None = Header(default=None)):
    global closed_visits
    if not x_user_id:
        return fail(422, "missing user")
    row = profiles.pop(x_user_id, None)
    if row is None:
        return fail(404, "account not found")
    closed_visits += row["past_visits"]
    mailing.pop(row["id"], None)
    directory.pop(row["id"], None)
    logger.info("account closed id=%s", row["id"])
    return Response(status_code=204)


@app.get("/admin/mailing-list")
def list_mailing():
    return {"entries": list(mailing.values())}


@app.get("/admin/search")
def search(q: str = ""):
    query = q.casefold()
    return {"hits": [
        row.copy() for row in directory.values()
        if query in row["name"].casefold()
        or any(query in address.casefold() for address in row["prior_addresses"])
    ]}


@app.get("/admin/export")
def export():
    return {"profiles": [row.copy() for row in profiles.values()]}


@app.get("/admin/visit-counts")
def counts():
    return {"total_past_visits": closed_visits + sum(
        row["past_visits"] for row in profiles.values()
    )}
