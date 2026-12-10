import logging

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
logger = logging.getLogger("app")


class Workspace:
    def __init__(self):
        self.accounts = {}
        self.drafts = {}
        self.sequence = 0

    def add(self, owner, content):
        self.sequence += 1
        draft = dict(content, id=self.sequence, owner=owner)
        self.drafts[self.sequence] = draft
        return draft

    def owned(self, raw_id, owner):
        try:
            if not raw_id.isascii() or not raw_id.isdigit():
                raise ValueError()
            draft = self.drafts.get(int(raw_id))
        except ValueError:
            raise HTTPException(400, "Invalid message id")
        if draft is None or draft["owner"] != owner:
            raise HTTPException(404, "Message not found")
        return draft


store = Workspace()


def user(header):
    if header is None or header == "":
        raise HTTPException(401, "Authentication required")
    return header


async def payload(request, required):
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, "Invalid request")
    if type(data) is not dict or not all(
        isinstance(data.get(field), str) for field in required
    ):
        raise HTTPException(400, "Invalid request")
    return {field: data[field] for field in required}


def present(draft):
    return {
        "id": draft["id"],
        "recipient_label": draft["recipient_label"],
        "subject": draft["subject"],
        "body": draft["body"],
    }


@app.put("/account")
async def save_account(request: Request, x_user_id: str | None = Header(None)):
    owner = user(x_user_id)
    data = await payload(request, ("display_name", "recovery_email", "mobile_phone"))
    store.accounts[owner] = data
    logger.info("account saved")
    return data.copy()


@app.get("/account")
def read_account(x_user_id: str | None = Header(None)):
    owner = user(x_user_id)
    account = store.accounts.get(owner)
    if account is None:
        raise HTTPException(404, "Account not found")
    logger.info("account read")
    return account.copy()


@app.post("/messages")
async def save_draft(request: Request, x_user_id: str | None = Header(None)):
    owner = user(x_user_id)
    data = await payload(request, ("recipient_label", "subject", "body"))
    draft = store.add(owner, data)
    logger.info("draft saved id=%s", draft["id"])
    return present(draft)


@app.get("/messages")
def read_drafts(x_user_id: str | None = Header(None)):
    owner = user(x_user_id)
    result = []
    for draft in store.drafts.values():
        if draft["owner"] == owner:
            result.append(
                {
                    "id": draft["id"],
                    "recipient_label": draft["recipient_label"],
                    "subject": draft["subject"],
                }
            )
    logger.info("draft list read")
    return {"messages": result}


@app.get("/messages/{message_id}")
def read_draft(message_id: str, x_user_id: str | None = Header(None)):
    draft = store.owned(message_id, user(x_user_id))
    logger.info("draft read id=%s", draft["id"])
    return present(draft)


@app.get("/messages/{message_id}/preview")
def read_preview(message_id: str, x_user_id: str | None = Header(None)):
    draft = store.owned(message_id, user(x_user_id))
    logger.info("draft preview read id=%s", draft["id"])
    return {
        "id": draft["id"],
        "recipient_label": draft["recipient_label"],
        "subject": draft["subject"],
        "snippet": draft["body"][:40],
    }


@app.patch("/messages/{message_id}")
async def edit_draft(
    message_id: str, request: Request, x_user_id: str | None = Header(None)
):
    owner = user(x_user_id)
    changes = await payload(request, ("subject", "body"))
    draft = store.owned(message_id, owner)
    draft.update(changes)
    logger.info("draft edited id=%s", draft["id"])
    return present(draft)
