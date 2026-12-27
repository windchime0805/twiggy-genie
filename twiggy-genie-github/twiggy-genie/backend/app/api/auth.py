from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.database import get_db
from app.models import Profile, User
from app.schemas.auth import LoginRequest, ProfileUpdate, SignupRequest, TokenResponse
from app.services.auth import create_token, hash_password, verify_password

router = APIRouter(prefix="/api")


@router.post("/auth/signup", response_model=TokenResponse, status_code=201)
def signup(body: SignupRequest, db: Session = Depends(get_db)):
    user = User(email=body.email.lower(), password_hash=hash_password(body.password))
    user.profile = Profile(**body.model_dump(exclude={"email", "password"}))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        raise HTTPException(409, "Email already registered")
    return TokenResponse(token=create_token(user.id))


@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not verify_password(user.password_hash if user else None, body.password):
        raise HTTPException(401, "Wrong email or password")
    return TokenResponse(token=create_token(user.id))


@router.get("/profile", response_model=ProfileUpdate)
def read_profile(user: User = Depends(current_user)):
    return ProfileUpdate.model_validate(user.profile, from_attributes=True)


@router.put("/profile", response_model=ProfileUpdate)
def update_profile(body: ProfileUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile = db.get(Profile, user.id)
    if profile.city != body.city:
        profile.lat = profile.lng = None
    for key, value in body.model_dump().items():
        setattr(profile, key, value)
    db.commit()
    return body
