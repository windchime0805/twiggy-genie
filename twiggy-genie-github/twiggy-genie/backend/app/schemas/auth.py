from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
ALLERGENS = {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
# "nuts" is ambiguous, so block both kinds: the safe direction
ALIASES = {"peanuts": ["peanut"], "tree_nuts": ["tree_nut"], "nuts": ["peanut", "tree_nut"],
           "milk": ["dairy"], "lactose": ["dairy"], "eggs": ["egg"], "soya": ["soy"]}


class ProfileData(BaseModel):
    """The fields every profile has. Also the body of /api/eval/token."""
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str
    budget: int = Field(default=500, gt=0, le=100_000)

    @field_validator("city")
    @classmethod
    def known_city(cls, value: str) -> str:
        for city in CITIES:
            if value.strip().lower() == city.lower():
                return city
        raise ValueError(f"city must be one of {CITIES}")

    @field_validator("allergens")
    @classmethod
    def known_allergens(cls, values: list[str]) -> list[str]:
        result: set[str] = set()
        for raw in values:
            key = raw.strip().lower().replace(" ", "_").replace("-", "_")
            names = ALIASES.get(key, [key])
            # Fail closed: silently ignoring an allergy would be dangerous
            if not set(names) <= ALLERGENS:
                raise ValueError(f"unknown allergen {raw!r}; use one of {sorted(ALLERGENS)}")
            result.update(names)
        return sorted(result)


class ProfileUpdate(ProfileData):
    model_config = ConfigDict(extra="forbid")  # e.g. a client-sent user_id is an error
    address: str = Field(min_length=3, max_length=300)


class SignupRequest(ProfileUpdate):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class TokenResponse(BaseModel):
    token: str
