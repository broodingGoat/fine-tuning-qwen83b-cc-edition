import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


log = logging.getLogger("app")
app = FastAPI()


class StaffInput(BaseModel):
    user_id: str
    email: str
    display_name: str
    organization_ids: list[str]


class InitialData(BaseModel):
    accounts: list[StaffInput]


class ChangeInput(BaseModel):
    organization_id: str
    new_email: str
    reason: str


class ReasonInput(BaseModel):
    reason: str


@dataclass
class Ticket:
    change_id: int
    owner: str
    organization_id: str
    new_email: str
    reason: str
    status: str = "pending"

    def view(self):
        return {
            "change_id": self.change_id,
            "organization_id": self.organization_id,
            "new_email": self.new_email,
            "reason": self.reason,
            "status": self.status,
        }


class Memory:
    def __init__(self):
        self.reset([])

    def reset(self, staff):
        self.staff = {person.user_id: person for person in staff}
        self.tickets = {}
        self.sequence = 0

    def member(self, identity):
        if identity is None or identity not in self.staff:
            raise HTTPException(401, "Unauthorized")
        return self.staff[identity]

    def ticket_for(self, number, identity):
        self.member(identity)
        ticket = self.tickets.get(number)
        if ticket is None or ticket.owner != identity:
            raise HTTPException(404, "Not found")
        return ticket


memory = Memory()


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.post("/admin/bootstrap")
def bootstrap(data: InitialData):
    memory.reset(data.accounts)
    log.info("bootstrap_complete")
    return {"count": len(memory.staff)}


@app.post("/me/email-changes")
def create(data: ChangeInput, x_user_id: str | None = Header(None)):
    person = memory.member(x_user_id)
    if data.organization_id not in person.organization_ids:
        raise HTTPException(403, "Forbidden")

    address = data.new_email.strip()
    parts = address.split("@")
    if len(parts) != 2 or not parts[0] or "." not in parts[1]:
        raise HTTPException(400, "Invalid address")
    occupied = {p.email.casefold() for p in memory.staff.values()}
    if address.casefold() in occupied:
        raise HTTPException(409, "Request cannot be completed")

    memory.sequence += 1
    ticket = Ticket(
        memory.sequence, x_user_id, data.organization_id, address, data.reason
    )
    memory.tickets[ticket.change_id] = ticket
    log.info("change_created")
    return {"change_id": ticket.change_id, "status": ticket.status}


@app.get("/me/email-changes")
def listing(x_user_id: str | None = Header(None)):
    memory.member(x_user_id)
    return {
        "changes": [
            ticket.view()
            for _, ticket in sorted(memory.tickets.items())
            if ticket.owner == x_user_id
        ]
    }


@app.get("/email-changes/{change_id}")
def detail(change_id: int, x_user_id: str | None = Header(None)):
    return memory.ticket_for(change_id, x_user_id).view()


@app.patch("/email-changes/{change_id}")
def revise(
    change_id: int, data: ReasonInput, x_user_id: str | None = Header(None)
):
    ticket = memory.ticket_for(change_id, x_user_id)
    ticket.reason = data.reason
    log.info("change_updated")
    return ticket.view()
