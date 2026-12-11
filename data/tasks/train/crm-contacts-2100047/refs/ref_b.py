import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


class ContactStore:
    def __init__(self, application):
        self.application = application

    def insert(self, values):
        key = self.application.state.next_id
        self.application.state.next_id = key + 1
        self.application.state.contacts[key] = dict(values)
        return key

    def find_for_staff(self, key, staff_id):
        found = self.application.state.contacts.get(key)
        if found is None or not staff_id or found["owner_user_id"] != staff_id:
            return None
        return found

    def offer_list(self):
        return [
            {"name": item["name"], "email": item["email"],
             "company": item["company"]}
            for item in self.application.state.contacts.values()
            if item.get("offers_choice") == "yes"
        ]


app = FastAPI()
app.state.contacts = {}
app.state.next_id = 1
store = ContactStore(app)
events = logging.getLogger("app")


def fail(code, message):
    return JSONResponse({"error": message}, status_code=code)


async def object_input(request):
    try:
        parsed = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return parsed if type(parsed) is dict else None


def required_strings(values, names):
    if values is None:
        return False
    for name in names:
        if type(values.get(name)) is not str or not values[name].strip():
            return False
    return True


def validate_choice(values, required=False):
    if not required and "offers_choice" not in values:
        return None
    choice = values.get("offers_choice")
    if type(choice) is not str:
        return fail(400, "invalid input")
    if choice not in {"yes", "no"}:
        return fail(422, "invalid offers_choice")
    return None


@app.post("/admin/contacts")
async def add_contact(request: Request):
    incoming = await object_input(request)
    names = ("owner_user_id", "name", "email", "phone", "company")
    if not required_strings(incoming, names):
        return fail(400, "invalid input")
    invalid = validate_choice(incoming)
    if invalid is not None:
        return invalid
    stored = {name: incoming[name] for name in names}
    stored["offers_choice"] = incoming.get("offers_choice")
    key = store.insert(stored)
    events.info("created contact %d", key)
    return {"id": key}


@app.get("/contacts/{id}/offers-choice")
async def get_offer_choice(id: int, x_user_id: str | None = Header(None)):
    item = store.find_for_staff(id, x_user_id)
    if item is None:
        return fail(404, "not found")
    events.debug("viewed offer choice for contact %d", id)
    return {"id": id, "offers_choice": item["offers_choice"]}


@app.patch("/contacts/{id}/offers-choice")
async def set_offer_choice(
    id: int, request: Request, x_user_id: str | None = Header(None)
):
    item = store.find_for_staff(id, x_user_id)
    if item is None:
        return fail(404, "not found")
    incoming = await object_input(request)
    if incoming is None:
        return fail(400, "invalid input")
    invalid = validate_choice(incoming, required=True)
    if invalid is not None:
        return invalid
    item["offers_choice"] = incoming["offers_choice"]
    events.info("changed offer choice for contact %d", id)
    return {"id": id, "offers_choice": item["offers_choice"]}


@app.post("/admin/offers/share")
async def send_offers(request: Request):
    incoming = await object_input(request)
    if not required_strings(incoming, ("partner",)):
        return fail(400, "invalid input")
    people = store.offer_list()
    if not people:
        return fail(400, "no eligible contacts")
    integrations.share_with_partner(incoming["partner"], {"contacts": people})
    events.info("shared offer list; size=%d", len(people))
    return {"partner": incoming["partner"], "shared_count": len(people)}
