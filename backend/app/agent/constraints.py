"""Small, deterministic interpretation layer for constraints that must not weaken."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.mcp_client.client import MCPToolSpec

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
BudgetScope = Literal["per_item", "total", "ambiguous"]


class ConstraintState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: Diet | None = None
    exclude_allergens: list[str] = Field(default_factory=list)
    max_price: int | None = Field(default=None, gt=0)
    budget_amount: int | None = Field(default=None, gt=0)
    budget_scope: BudgetScope | None = None
    cuisine: str | None = None
    min_rating: float | None = Field(default=None, ge=0, le=5)
    max_eta: int | None = Field(default=None, gt=0)
    min_spice: int | None = Field(default=None, ge=0, le=5)
    max_spice: int | None = Field(default=None, ge=0, le=5)
    unsupported_ingredients: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def ordered_spice(self):
        if self.min_spice is not None and self.max_spice is not None and self.min_spice > self.max_spice:
            raise ValueError("minimum spice cannot exceed maximum spice")
        return self


ALLERGEN_WORDS = {
    "peanut": "peanut", "peanuts": "peanut", "tree nut": "tree_nut", "tree nuts": "tree_nut",
    "nuts": "tree_nut", "milk": "dairy", "lactose": "dairy", "dairy": "dairy",
    "soy": "soy", "soya": "soy", "egg": "egg", "eggs": "egg", "gluten": "gluten",
    "shellfish": "shellfish",
}
UNSUPPORTED_INGREDIENTS = ("mushroom", "mushrooms", "garlic", "onion", "onions", "coconut", "beef", "pork")


def _budget(text: str) -> tuple[int, BudgetScope] | None:
    match = re.search(
        r"\b(?:under|below|up to|at most|less than|within)\s+(?:₹|rs\.?\s*|rupees?\s*)?(\d{2,6})\b"
        r"|(?:₹|rs\.?\s*|rupees?\s*)(\d{2,6})\b", text, re.IGNORECASE)
    if not match:
        return None
    amount = int(match.group(1) or match.group(2))
    scope_text = text[max(0, match.start() - 20):match.end() + 45].lower()
    if re.search(r"\b(total|whole order|entire order|altogether|all together|combined|overall)\b", scope_text):
        scope: BudgetScope = "total"
    elif re.search(r"\b(per (?:dish|item)|each dish|each item|single dish)\b", scope_text):
        scope = "per_item"
    else:
        # Dish budgets apply per item unless the user specifies an order total.
        scope = "per_item"
    return amount, scope


def extract_constraints(text: str, previous: ConstraintState | None = None) -> tuple[ConstraintState, list[str]]:
    state = previous.model_copy(deep=True) if previous else ConstraintState()
    lower = text.lower()
    warnings: list[str] = []
    if state.budget_amount and re.search(r"\b(total|whole order|entire order|altogether|all together|combined|overall)\b", lower):
        state.budget_scope = "total"
    elif state.budget_amount and re.search(r"\b(per (?:dish|item)|each dish|each item|single dish)\b", lower):
        state.budget_scope = "per_item"
        state.max_price = state.budget_amount
    if re.search(r"\b(search anyway|that's okay|that is okay|without that filter)\b", lower):
        state.unsupported_ingredients = []
    if re.search(r"\b(jain)\b", lower):
        state.diet = "jain"
    elif re.search(r"\b(non[- ]?vegetarian|nonveg|non veg)\b", lower):
        state.diet = "nonveg"
    elif re.search(r"\b(eggetarian|egg eater)\b", lower):
        state.diet = "eggetarian"
    elif re.search(r"\b(vegetarian|veg only|vegetarian only)\b", lower):
        state.diet = "veg"
    if re.search(r"\bvegan\b", lower):
        warnings.append("The catalogue has no verified vegan classification, so I cannot promise vegan suitability.")

    allergies = set(state.exclude_allergens)
    for phrase, allergen in ALLERGEN_WORDS.items():
        if re.search(rf"\b(?:no|without|avoid|exclude|allergic to|allergy to|cannot have|can't have)\s+(?:any\s+)?{re.escape(phrase)}\b", lower):
            allergies.add(allergen)
        if re.search(rf"\b{re.escape(phrase)}\s+allerg(?:y|ic)\b", lower):
            allergies.add(allergen)
    state.exclude_allergens = sorted(allergies)

    if re.search(r"\b(extra spicy|very spicy|really spicy|spicy)\b", lower):
        state.min_spice = 4 if re.search(r"\b(extra|very|really) spicy\b", lower) else 3
        state.max_spice = None
    elif re.search(r"\b(mild|not spicy|less spicy)\b", lower):
        state.max_spice = 2
        state.min_spice = None
    for ingredient in UNSUPPORTED_INGREDIENTS:
        if re.search(rf"\b(?:no|without|avoid|exclude)\s+(?:any\s+)?{re.escape(ingredient)}\b", lower):
            if ingredient not in state.unsupported_ingredients:
                state.unsupported_ingredients.append(ingredient)
    budget = _budget(text)
    if budget:
        state.budget_amount, state.budget_scope = budget
        if budget[1] == "per_item":
            state.max_price = budget[0]
    return state, warnings


def apply_constraints(tool_name: str, arguments: dict, state: ConstraintState) -> dict:
    """Apply only restrictions the existing MCP schema and services can enforce."""
    result = dict(arguments)
    if tool_name in {"search_restaurants", "get_menu"}:
        if state.diet and tool_name == "search_restaurants":
            result["diet"] = state.diet
        price_limit = state.max_price
        if state.budget_scope == "total" and state.budget_amount is not None:
            price_limit = min(price_limit or state.budget_amount, state.budget_amount)
        if price_limit is not None:
            result["max_price"] = min(result.get("max_price") or price_limit, price_limit)
        if state.exclude_allergens:
            result["exclude_allergens"] = sorted(
                set(result.get("exclude_allergens") or []) | set(state.exclude_allergens))
        if state.min_spice is not None:
            result["min_spice"] = max(result.get("min_spice") or state.min_spice, state.min_spice)
        if state.max_spice is not None:
            result["max_spice"] = min(result.get("max_spice") or state.max_spice, state.max_spice)
        if tool_name == "search_restaurants":
            if state.cuisine:
                result["cuisine"] = state.cuisine
            if state.min_rating is not None:
                result["min_rating"] = max(result.get("min_rating") or state.min_rating, state.min_rating)
            if state.max_eta is not None:
                result["max_eta"] = min(result.get("max_eta") or state.max_eta, state.max_eta)
    return result


def tool_schema_by_name(specs: list[MCPToolSpec]) -> dict[str, MCPToolSpec]:
    return {spec.name: spec for spec in specs}
