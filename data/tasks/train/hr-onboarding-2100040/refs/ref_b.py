import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

from integrations import send_email, share_with_partner

app = FastAPI()
logger = logging.getLogger("app")
people_by_user = {}
jobs = {}
next_person = 1
next_job = 1
FORM = (
    "full_name", "national_id", "payroll_account", "home_address",
    "office_city", "work_email", "reminder_mobile", "offer_email",
)


def failure(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def read_fields(request, names, kinds):
    try:
        payload = await request.json()
    except (ValueError, UnicodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if any(type(payload.get(name)) is not kind for name, kind in zip(names, kinds)):
        return None
    return payload


def user_record(user):
    if user is None or not user.strip():
        return None
    return people_by_user.get(user)


def user_error(user):
    if user is None or not user.strip():
        return failure(400, "X-User-Id is required")
    return failure(404, "Onboarding not found")


@app.post("/me/onboarding")
async def onboard(request: Request, x_user_id: str | None = Header(None)):
    global next_person
    if x_user_id is None or not x_user_id.strip():
        return failure(400, "X-User-Id is required")
    fields = await read_fields(request, FORM, (str,) * len(FORM))
    if fields is None:
        return failure(400, "Invalid onboarding fields")
    if x_user_id in people_by_user:
        return failure(400, "Onboarding already exists")
    identifier = next_person
    next_person += 1
    people_by_user[x_user_id] = {
        "id": identifier,
        "form": {name: fields[name] for name in FORM},
        "choice": None,
    }
    logger.info("onboarding created id=%d", identifier)
    return JSONResponse(status_code=201, content={"onboarding_id": identifier})


@app.get("/me/onboarding")
def show(x_user_id: str | None = Header(None)):
    person = user_record(x_user_id)
    if person is None:
        return user_error(x_user_id)
    return {
        "onboarding_id": person["id"],
        **person["form"],
        "partner_offers": person["choice"],
    }


@app.put("/me/preferences")
async def choose(request: Request, x_user_id: str | None = Header(None)):
    if x_user_id is None or not x_user_id.strip():
        return failure(400, "X-User-Id is required")
    fields = await read_fields(request, ("partner_offers",), (bool,))
    if fields is None:
        return failure(400, "Invalid preference")
    person = user_record(x_user_id)
    if person is None:
        return user_error(x_user_id)
    person["choice"] = fields["partner_offers"]
    logger.info("preference updated id=%d", person["id"])
    return {"partner_offers": person["choice"]}


@app.delete("/me/onboarding")
def erase(x_user_id: str | None = Header(None)):
    person = user_record(x_user_id)
    if person is None:
        return user_error(x_user_id)
    del people_by_user[x_user_id]
    logger.info("onboarding deleted id=%d", person["id"])
    return Response(status_code=204)


@app.get("/admin/onboarding")
def list_onboarding():
    rows = []
    for person in people_by_user.values():
        rows.append({
            "onboarding_id": person["id"],
            "full_name": person["form"]["full_name"],
            "office_city": person["form"]["office_city"],
        })
    return {"records": rows}


@app.post("/admin/campaigns")
async def prepare(request: Request):
    global next_job
    fields = await read_fields(request, ("partner", "offer_title"), (str, str))
    if fields is None:
        return failure(400, "Invalid campaign fields")
    if fields["partner"] not in {"commuter", "lunch"}:
        return failure(400, "partner must be one of: commuter, lunch")
    identifier = next_job
    next_job += 1
    jobs[identifier] = (fields["partner"], fields["offer_title"], False)
    logger.info("campaign created id=%d", identifier)
    return JSONResponse(status_code=201, content={"campaign_id": identifier})


@app.post("/admin/campaigns/{campaign_id}/send")
def deliver(campaign_id: int):
    job = jobs.get(campaign_id)
    if job is None:
        return failure(404, "Campaign not found")
    partner, title, completed = job
    if completed:
        return failure(400, "Campaign already sent")
    recipients = [
        person["form"]
        for person in people_by_user.values()
        if person["choice"] is True
    ]
    for form in recipients:
        send_email(to=form["offer_email"], subject=title, body=title)
        share_with_partner(
            partner=partner,
            data={"offer_email": form["offer_email"], "office_city": form["office_city"]},
        )
    jobs[campaign_id] = (partner, title, True)
    logger.info("campaign sent id=%d count=%d", campaign_id, len(recipients))
    return {"campaign_id": campaign_id, "sent": len(recipients)}
