import logging
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger("app")

REQUIRED = {
    "full_name", "work_email", "mobile_phone", "birth_date",
    "national_id_number", "payroll_iban", "street_address", "city",
    "onboarding_stage",
}


class Memory:
    def __init__(self):
        self.reset()

    def reset(self):
        self.next_id = 1
        self.people = {}
        self.by_user = {}
        self.address_book = {}
        self.city_cards = {}


store = Memory()
app.state.reset = store.reset


def failure(code, text):
    return JSONResponse({"error": text}, status_code=code)


def user_from(request):
    user = request.headers.get("X-User-Id", "")
    return user if user.strip() else None


def account_for(request):
    user = user_from(request)
    if user is None:
        return None, failure(400, "X-User-Id required")
    number = store.by_user.get(user)
    person = store.people.get(number)
    if person is None:
        return None, failure(404, "not found")
    return person, None


def card(person):
    keys = ("id", "full_name", "city", "onboarding_stage")
    return {key: person[key] for key in keys}


@app.post("/onboarding")
async def create(request: Request):
    user = user_from(request)
    if user is None:
        return failure(400, "X-User-Id required")
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return failure(400, "invalid input")
    if not isinstance(body, dict):
        return failure(400, "invalid input")
    for key in REQUIRED:
        if key not in body or type(body[key]) is not str or not body[key].strip():
            return failure(400, "invalid input")
    if body["onboarding_stage"] not in {"draft", "ready"}:
        return failure(400, "onboarding_stage must be one of: draft, ready")
    if user in store.by_user:
        return failure(400, "account unavailable")

    number = store.next_id
    store.next_id += 1
    person = {"id": number}
    person.update({key: body[key] for key in REQUIRED})
    store.people[number] = person
    store.by_user[user] = number
    store.address_book[number] = {
        "id": number,
        "full_name": body["full_name"],
        "work_email": body["work_email"],
    }
    store.city_cards[number] = {
        "id": number,
        "full_name": body["full_name"],
        "city": body["city"],
    }
    logger.info("created onboarding %d", number)
    return {"id": number}


@app.get("/me")
def current(request: Request):
    person, problem = account_for(request)
    if problem is not None:
        return problem
    logger.info("read onboarding %d", person["id"])
    return card(person)


@app.post("/me/close-account")
def close(request: Request):
    person, problem = account_for(request)
    if problem is not None:
        return problem
    if person["onboarding_stage"] != "ready":
        return failure(400, "account is not ready")
    number = person["id"]
    store.people.pop(number)
    store.by_user.pop(user_from(request))
    store.address_book.pop(number, None)
    store.city_cards.pop(number, None)
    logger.info("closed onboarding %d", number)
    return {"id": number, "status": "deleted"}


@app.get("/admin/onboarding/{id}")
def staff_detail(id: str):
    if not id.isdecimal():
        return failure(404, "not found")
    person = store.people.get(int(id))
    if person is None:
        return failure(404, "not found")
    logger.info("staff read onboarding %d", person["id"])
    return card(person)


@app.get("/admin/mailing-list")
def staff_mailing():
    logger.info("listed onboarding mailing entries")
    return {"entries": list(store.address_book.values())}


@app.get("/admin/search")
def staff_search(city: str | None = None):
    if city is None:
        return failure(400, "city required")
    logger.info("searched onboarding city")
    return {
        "entries": [
            item for item in store.city_cards.values()
            if item["city"] == city
        ]
    }


@app.get("/admin/export")
def staff_export():
    logger.info("exported onboarding summaries")
    return {
        "entries": [
            {key: person[key] for key in ("id", "full_name", "city")}
            for person in store.people.values()
        ]
    }
