from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Profile, User
from app.schemas.auth import ProfileData, TokenResponse
from app.services.auth import create_token

router = APIRouter(prefix="/api/eval")


@router.post("/token", response_model=TokenResponse)
def eval_token(body: ProfileData, db: Session = Depends(get_db)):
    """Public by contract: every call makes a brand new, isolated user."""
    user = User(is_eval=True)
    user.profile = Profile(address=f"Evaluation address, {body.city}", **body.model_dump())
    db.add(user)
    db.commit()
    return TokenResponse(token=create_token(user.id))
