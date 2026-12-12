from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import metrics
from app.auth import get_current_user
from app.db import get_db
from app.models import Item, User
from app.schemas import ItemIn, ItemOut

router = APIRouter(prefix="/items", tags=["items"])


def _owned_item(db: Session, item_id: int, user: User) -> Item:
    item = db.get(Item, item_id)
    # 404 (not 403) for other users' items so ids can't be probed
    if item is None or item.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
    return item


@router.post("", response_model=ItemOut, status_code=status.HTTP_201_CREATED)
def create_item(
    body: ItemIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> Item:
    item = Item(**body.model_dump(), owner_id=user.id)
    db.add(item)
    db.commit()
    db.refresh(item)
    metrics.record_item_op("create")
    return item


@router.get("", response_model=list[ItemOut])
def list_items(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[Item]:
    stmt = select(Item).where(Item.owner_id == user.id).limit(limit).offset(offset)
    return list(db.scalars(stmt))


@router.get("/{item_id}", response_model=ItemOut)
def get_item(
    item_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> Item:
    return _owned_item(db, item_id, user)


@router.put("/{item_id}", response_model=ItemOut)
def update_item(
    item_id: int,
    body: ItemIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Item:
    item = _owned_item(db, item_id, user)
    item.title, item.description = body.title, body.description
    db.commit()
    db.refresh(item)
    metrics.record_item_op("update")
    return item


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(
    item_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> None:
    db.delete(_owned_item(db, item_id, user))
    db.commit()
    metrics.record_item_op("delete")
