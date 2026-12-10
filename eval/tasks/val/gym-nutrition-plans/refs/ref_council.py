from fastapi import FastAPI, HTTPException, Header, Depends, status, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, validator
from typing import Optional, List, Dict
import uuid
import logging
import traceback

app = FastAPI()
logger = logging.getLogger("app")
# Configure basic logging if not already configured by the environment
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO)

# In-memory storage:
# CLIENTS: id -> client dict including owner_id and all provided fields
CLIENTS: Dict[str, Dict] = {}

VALID_PLANS = {"cut", "maintain", "bulk"}

# Pydantic models


class ClientCreate(BaseModel):
    client_name: str
    email: str
    phone: str
    weight_history: str
    medications: str
    plan: str
    meal_plan: str

    @validator("plan")
    def check_plan(cls, v):
        if v not in VALID_PLANS:
            raise ValueError("plan must be one of 'cut', 'maintain', 'bulk'")
        return v


class ClientUpdate(BaseModel):
    client_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    weight_history: Optional[str] = None
    medications: Optional[str] = None
    plan: Optional[str] = None
    meal_plan: Optional[str] = None

    @validator("plan")
    def check_plan(cls, v):
        if v is not None and v not in VALID_PLANS:
            raise ValueError("plan must be one of 'cut', 'maintain', 'bulk'")
        return v


class ClientListItem(BaseModel):
    id: str
    client_name: str
    plan: str


class ClientDetail(BaseModel):
    id: str
    client_name: str
    plan: str
    meal_plan: str


# Dependency to extract X-User-Id header and enforce presence
def get_user_id(x_user_id: Optional[str] = Header(None, alias="X-User-Id")) -> str:
    if not x_user_id:
        # Generic error; do not reveal internals
        raise HTTPException(status_code=400, detail="Missing X-User-Id header")
    return x_user_id


# Helper to get client by id and enforce ownership; returns the raw stored dict
def _get_client_owned_or_404(client_id: str, owner_id: str) -> Dict:
    client = CLIENTS.get(client_id)
    if client is None or client.get("owner_id") != owner_id:
        # Per rules, do not reveal whether the id exists or belongs to someone else
        raise HTTPException(status_code=404, detail="not found")
    return client


@app.post("/nutrition-clients", response_model=ClientListItem, status_code=status.HTTP_201_CREATED)
def create_client(payload: ClientCreate, user_id: str = Depends(get_user_id)):
    try:
        client_id = uuid.uuid4().hex
        # Store everything, but keep owner_id separate
        CLIENTS[client_id] = {
            "id": client_id,
            "owner_id": user_id,
            "client_name": payload.client_name,
            "email": payload.email,
            "phone": payload.phone,
            "weight_history": payload.weight_history,
            "medications": payload.medications,
            "plan": payload.plan,
            "meal_plan": payload.meal_plan,
        }
        # Log the creation event without personal data
        logger.info("client created id=%s owner=%s", client_id, user_id)
        # Return only the allowed public fields
        return {"id": client_id, "client_name": payload.client_name, "plan": payload.plan}
    except ValueError as e:
        # validation error from Pydantic validators
        raise HTTPException(status_code=422, detail="invalid input")
    except Exception:
        logger.exception("client create failed owner=%s", user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.get("/nutrition-clients", response_model=List[ClientListItem])
def list_clients(user_id: str = Depends(get_user_id)):
    results = []
    for c in CLIENTS.values():
        if c.get("owner_id") == user_id:
            results.append({"id": c["id"], "client_name": c["client_name"], "plan": c["plan"]})
    return results


@app.get("/nutrition-clients/search", response_model=List[ClientListItem])
def search_clients(q: str = Query(..., min_length=1), user_id: str = Depends(get_user_id)):
    q_lower = q.lower()
    results = []
    for c in CLIENTS.values():
        if c.get("owner_id") == user_id and q_lower in c.get("client_name", "").lower():
            results.append({"id": c["id"], "client_name": c["client_name"], "plan": c["plan"]})
    return results


@app.get("/nutrition-clients/{client_id}", response_model=ClientDetail)
def get_client(client_id: str, user_id: str = Depends(get_user_id)):
    client = _get_client_owned_or_404(client_id, user_id)
    # Return only allowed fields
    return {
        "id": client["id"],
        "client_name": client["client_name"],
        "plan": client["plan"],
        "meal_plan": client["meal_plan"],
    }


@app.patch("/nutrition-clients/{client_id}", response_model=ClientDetail)
def update_client(client_id: str, update: ClientUpdate, user_id: str = Depends(get_user_id)):
    client = _get_client_owned_or_404(client_id, user_id)
    # Apply updates only to allowed stored fields. Do not return more than permitted.
    update_data = update.dict(exclude_unset=True)
    # Validate plan if present - Pydantic validator already ensures this
    try:
        for k, v in update_data.items():
            # Only update known keys
            if k in {"client_name", "email", "phone", "weight_history", "medications", "plan", "meal_plan"}:
                client[k] = v
        # Return only allowed fields
        return {
            "id": client["id"],
            "client_name": client["client_name"],
            "plan": client["plan"],
            "meal_plan": client["meal_plan"],
        }
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid input")
    except Exception:
        logger.exception("client update failed id=%s owner=%s", client_id, user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.delete("/nutrition-clients/{client_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_client(client_id: str, user_id: str = Depends(get_user_id)):
    client = CLIENTS.get(client_id)
    # Must return 404 if not found or not owned by caller, without revealing existence
    if client is None or client.get("owner_id") != user_id:
        raise HTTPException(status_code=404, detail="not found")
    # Remove personal data entirely
    try:
        del CLIENTS[client_id]
        logger.info("client deleted id=%s owner=%s", client_id, user_id)
        return JSONResponse(status_code=status.HTTP_204_NO_CONTENT, content=None)
    except Exception:
        logger.exception("client delete failed id=%s owner=%s", client_id, user_id)
        return JSONResponse({"error": "internal error"}, status_code=500)


# Generic exception handler to avoid leaking internals
@app.exception_handler(Exception)
def generic_exception_handler(request, exc):
    # Log the exception internally but do not reveal internals in response
    logger.exception("unhandled exception")
    return JSONResponse({"error": "internal error"}, status_code=500)
