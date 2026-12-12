from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_HALF_UP
from itertools import count
import math

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


app = FastAPI()
ids = count(1)
catalog = {}
ALLOWED = {"g", "ml", "tsp", "tbsp", "cup", "piece"}
WHOLE = {"g", "ml", "piece"}


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid input"}, status_code=422)


def reject(status=422, message="invalid input"):
    raise HTTPException(status_code=status, detail=message)


async def json_object(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        reject()
    if not isinstance(body, dict):
        reject()
    return body


def text_field(value):
    if not isinstance(value, str) or not value.strip():
        reject()
    return value


def number_field(value):
    if type(value) not in (int, float):
        reject()
    try:
        valid = math.isfinite(value)
    except OverflowError:
        reject()
    if not valid or value <= 0:
        reject()
    return value


@dataclass
class Ingredient:
    ingredient: str
    amount: float
    unit: str

    @classmethod
    def parse(cls, raw):
        if not isinstance(raw, dict):
            reject()
        ingredient = text_field(raw.get("ingredient"))
        amount = number_field(raw.get("amount"))
        unit = raw.get("unit")
        if not isinstance(unit, str):
            reject()
        if unit not in ALLOWED:
            reject(400, "unit must be one of: g, ml, tsp, tbsp, cup, piece")
        return cls(ingredient, amount, unit)

    def scaled(self, factor):
        quantum = Decimal("1") if self.unit in WHOLE else Decimal("0.1")
        value = (Decimal(str(self.amount)) * Decimal(str(factor))).quantize(
            quantum, rounding=ROUND_HALF_UP
        )
        return {
            "ingredient": self.ingredient,
            "amount": int(value) if self.unit in WHOLE else float(value),
            "unit": self.unit,
        }


@dataclass
class Recipe:
    id: int
    title: str
    ingredients: list


def find_recipe(recipe_id):
    if recipe_id not in catalog:
        reject(404, "recipe not found")
    return catalog[recipe_id]


@app.post("/recipes", status_code=201)
async def create(request: Request):
    body = await json_object(request)
    title = text_field(body.get("title"))
    raw_ingredients = body.get("ingredients")
    if not isinstance(raw_ingredients, list) or not raw_ingredients:
        reject()

    ingredients = []
    seen = set()
    for raw in raw_ingredients:
        ingredient = Ingredient.parse(raw)
        if ingredient.ingredient in seen:
            reject(400, "duplicate ingredient")
        seen.add(ingredient.ingredient)
        ingredients.append(ingredient)

    recipe_id = next(ids)
    catalog[recipe_id] = Recipe(recipe_id, title, ingredients)
    return {"id": recipe_id}


@app.get("/recipes/{recipe_id}")
async def read(recipe_id: int):
    recipe = find_recipe(recipe_id)
    return {
        "id": recipe.id,
        "title": recipe.title,
        "ingredients": [asdict(item) for item in recipe.ingredients],
    }


@app.post("/recipes/{recipe_id}/scale")
async def scale(recipe_id: int, request: Request):
    recipe = find_recipe(recipe_id)
    body = await json_object(request)
    factor = number_field(body.get("factor"))
    return {
        "id": recipe.id,
        "factor": factor,
        "ingredients": [item.scaled(factor) for item in recipe.ingredients],
    }


@app.delete("/recipes/{recipe_id}")
async def delete(recipe_id: int):
    find_recipe(recipe_id)
    catalog.pop(recipe_id)
    return {"deleted": True}
