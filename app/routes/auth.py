from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import metrics
from app.auth import (
    burn_hash_time,
    create_access_token,
    hash_password,
    verify_password,
)
from app.db import get_db
from app.models import User
from app.schemas import Credentials, Token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: Credentials, db: Session = Depends(get_db)) -> dict:
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Username already taken")
    db.add(User(username=body.username, password_hash=hash_password(body.password)))
    db.commit()
    return {"username": body.username}


@router.post("/login", response_model=Token)
def login(body: Credentials, db: Session = Depends(get_db)) -> Token:
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None:
        burn_hash_time(body.password)
        ok = False
    else:
        ok = verify_password(body.password, user.password_hash)
    metrics.record_login("success" if ok else "bad_credentials")
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    return Token(access_token=create_access_token(body.username))
