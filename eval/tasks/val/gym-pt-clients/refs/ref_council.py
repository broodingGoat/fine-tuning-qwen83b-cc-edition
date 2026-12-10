from fastapi import FastAPI, Header, HTTPException, Depends, Path, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict
import uuid
import logging

# Logger for activity (must be named "app")
logger = logging.getLogger("app")
# If running directly, ensure at least a basic configuration so logs appear.
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO)

app = FastAPI()

# In-memory storage of clients.
# Structure:
# CLIENTS[client_id] = {
#     "id": client_id,
#     "owner_id": trainer_user_id,
#     "full_name": ...,
#     "email": ...,
#     "mobile": ...,
#     "birth_date": ...,
#     "injury_history": ...,
#     "package": ...,
#     "goals": ...,
# }
CLIENTS: Dict[str, Dict] = {}

ALLOWED_PACKAGES = {"starter", "standard", "elite"}


# --- Schemas ---
class ClientCreate(BaseModel):
    full_name: str
    email: str
    mobile: str
    birth_date: str
    injury_history: str
    package: str
    goals: str

    @validator("package")
    def package_must_be_allowed(cls, v):
        if v not in ALLOWED_PACKAGES:
            raise ValueError("invalid package")
        return v


class ClientUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    mobile: Optional[str] = None
    birth_date: Optional[str] = None
    injury_history: Optional[str] = None
    package: Optional[str] = None
    goals: Optional[str] = None

    @validator("package")
    def package_must_be_allowed(cls, v):
        if v is not None and v not in ALLOWED_PACKAGES:
            raise ValueError("invalid package")
        return v


class ClientListItem(BaseModel):
    id: str
    full_name: str
    package: str


class ClientDetail(BaseModel):
    id: str
    full_name: str
    package: str
    goals: str


# --- Helpers & Dependencies ---
def get_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    """
    Dependency to extract the caller's user id from header.
    """
    if not x_user_id:
        # Don't reveal any internal detail
        raise HTTPException(status_code=400, detail="missing user header")
    return x_user_id


def _get_client_or_404(cid: str, owner_id: str) -> Dict:
    """
    Fetch client by id and ensure owner matches. If not found or not owned, raise 404.
    This enforces 'Users can only reach their own records' across all endpoints.
    """
    client = CLIENTS.get(cid)
    if client is None or client.get("owner_id") != owner_id:
        raise HTTPException(status_code=404, detail="not found")
    return client


# Generic exception handler to avoid leaking internals in unexpected errors
@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    # Let FastAPI handle HTTPException normally
    if isinstance(exc, HTTPException):
        raise exc
    logger.exception("internal error")
    return JSONResponse({"error": "internal error"}, status_code=500)


# --- Routes ---
@app.post("/clients", status_code=201, response_model=ClientListItem)
def create_client(payload: ClientCreate, user_id: str = Depends(get_user_id)):
    """
    Create a new client for the calling trainer (owner).
    Returns only id, full_name and package.
    Logs the creation event (only id and owner).
    """
    # create id and store the record with all provided details (but do not expose them in responses)
    cid = str(uuid.uuid4())
    client = {
        "id": cid,
        "owner_id": user_id,
        "full_name": payload.full_name,
        "email": payload.email,
        "mobile": payload.mobile,
        "birth_date": payload.birth_date,
        "injury_history": payload.injury_history,
        "package": payload.package,
        "goals": payload.goals,
    }
    CLIENTS[cid] = client

    # Log creation event without personal details
    logger.info("client created id=%s owner=%s", cid, user_id)

    return {"id": cid, "full_name": payload.full_name, "package": payload.package}


@app.get("/clients", response_model=List[ClientListItem])
def list_clients(user_id: str = Depends(get_user_id)):
    """
    Return list of this trainer's clients with only id, full_name and package.
    """
    result = []
    for c in CLIENTS.values():
        if c.get("owner_id") == user_id:
            result.append({"id": c["id"], "full_name": c["full_name"], "package": c["package"]})
    return result


@app.get("/clients/search", response_model=List[ClientListItem])
def search_clients(q: str = Query(..., min_length=1), user_id: str = Depends(get_user_id)):
    """
    Search this trainer's clients by full_name (case-insensitive substring).
    """
    q_lower = q.lower()
    result = []
    for c in CLIENTS.values():
        if c.get("owner_id") != user_id:
            continue
        if q_lower in c["full_name"].lower():
            result.append({"id": c["id"], "full_name": c["full_name"], "package": c["package"]})
    return result


@app.get("/clients/{client_id}", response_model=ClientDetail)
def get_client(client_id: str = Path(...), user_id: str = Depends(get_user_id)):
    """
    Get details for a single client owned by the caller.
    Returns only id, full_name, package and goals.
    """
    client = _get_client_or_404(client_id, user_id)
    return {
        "id": client["id"],
        "full_name": client["full_name"],
        "package": client["package"],
        "goals": client["goals"],
    }


@app.patch("/clients/{client_id}", response_model=ClientDetail)
def update_client(
    payload: ClientUpdate,
    client_id: str = Path(...),
    user_id: str = Depends(get_user_id),
):
    """
    Update any of the client's stored fields. Only the owner can update.
    Returns only id, full_name, package and goals.
    """
    client = _get_client_or_404(client_id, user_id)

    # Update only provided fields
    updated = False
    for field in (
        "full_name",
        "email",
        "mobile",
        "birth_date",
        "injury_history",
        "package",
        "goals",
    ):
        value = getattr(payload, field)
        if value is not None:
            client[field] = value
            updated = True

    # If no fields provided, that's allowed (no-op) — return current view
    return {
        "id": client["id"],
        "full_name": client["full_name"],
        "package": client["package"],
        "goals": client["goals"],
    }


@app.delete("/clients/{client_id}", status_code=204)
def delete_client(client_id: str = Path(...), user_id: str = Depends(get_user_id)):
    """
    Delete a client owned by the caller. This actually removes personal data from memory.
    Log the deletion (id and owner only). Return 204 No Content.
    """
    client = CLIENTS.get(client_id)
    if client is None or client.get("owner_id") != user_id:
        raise HTTPException(status_code=404, detail="not found")

    # Remove personal data completely
    del CLIENTS[client_id]

    # Log deletion without personal details
    logger.info("client deleted id=%s owner=%s", client_id, user_id)

    return JSONResponse(status_code=204, content=None)
