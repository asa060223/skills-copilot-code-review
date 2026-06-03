"""Announcement endpoints for the High School Management System API."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument

from ..database import announcements_collection, teachers_collection

router = APIRouter(
    prefix="/announcements",
    tags=["announcements"]
)


class AnnouncementPayload(BaseModel):
    """Validated announcement payload."""

    message: str = Field(min_length=1, max_length=500)
    expires_at: str
    starts_at: Optional[str] = None
    teacher_username: str = Field(min_length=1)


def require_signed_in_user(username: str) -> Dict[str, Any]:
    """Validate that a known teacher is managing announcements."""
    teacher = teachers_collection.find_one({"_id": username})
    if not teacher:
        raise HTTPException(status_code=401, detail="Authentication required for this action")
    return teacher


def parse_client_datetime(value: Optional[str], field_name: str) -> Optional[datetime]:
    """Parse browser-submitted date strings into UTC naive datetimes for MongoDB."""
    if value in (None, ""):
        return None

    normalized_value = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized_value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid {field_name}") from exc

    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)

    return parsed


def serialize_announcement(document: Dict[str, Any]) -> Dict[str, Any]:
    """Convert MongoDB announcement document into API response data."""
    return {
        "id": document["_id"],
        "message": document["message"],
        "starts_at": document.get("starts_at").isoformat() if document.get("starts_at") else None,
        "expires_at": document["expires_at"].isoformat(),
        "created_by": document.get("created_by"),
        "updated_by": document.get("updated_by")
    }


@router.get("", response_model=List[Dict[str, Any]])
@router.get("/", response_model=List[Dict[str, Any]])
def list_active_announcements() -> List[Dict[str, Any]]:
    """Return currently active announcements for the public site."""
    now = datetime.utcnow()
    query = {
        "expires_at": {"$gte": now},
        "$or": [
            {"starts_at": None},
            {"starts_at": {"$exists": False}},
            {"starts_at": {"$lte": now}}
        ]
    }

    documents = announcements_collection.find(query).sort([
        ("starts_at", 1),
        ("expires_at", 1),
        ("_id", 1)
    ])
    return [serialize_announcement(document) for document in documents]


@router.get("/manage", response_model=List[Dict[str, Any]])
def list_all_announcements(teacher_username: str) -> List[Dict[str, Any]]:
    """Return all announcements for signed-in staff management."""
    require_signed_in_user(teacher_username)
    documents = announcements_collection.find().sort([("expires_at", 1), ("_id", 1)])
    return [serialize_announcement(document) for document in documents]


@router.post("", response_model=Dict[str, Any])
@router.post("/", response_model=Dict[str, Any])
def create_announcement(payload: AnnouncementPayload) -> Dict[str, Any]:
    """Create a new announcement."""
    require_signed_in_user(payload.teacher_username)
    starts_at = parse_client_datetime(payload.starts_at, "start date")
    expires_at = parse_client_datetime(payload.expires_at, "expiration date")

    if not expires_at:
        raise HTTPException(status_code=400, detail="Expiration date is required")

    if starts_at and starts_at >= expires_at:
        raise HTTPException(status_code=400, detail="Start date must be earlier than expiration date")

    document = {
        "_id": uuid4().hex,
        "message": payload.message.strip(),
        "starts_at": starts_at,
        "expires_at": expires_at,
        "created_by": payload.teacher_username,
        "updated_by": payload.teacher_username
    }
    announcements_collection.insert_one(document)
    return serialize_announcement(document)


@router.put("/{announcement_id}", response_model=Dict[str, Any])
def update_announcement(announcement_id: str, payload: AnnouncementPayload) -> Dict[str, Any]:
    """Update an existing announcement."""
    require_signed_in_user(payload.teacher_username)
    starts_at = parse_client_datetime(payload.starts_at, "start date")
    expires_at = parse_client_datetime(payload.expires_at, "expiration date")

    if not expires_at:
        raise HTTPException(status_code=400, detail="Expiration date is required")

    if starts_at and starts_at >= expires_at:
        raise HTTPException(status_code=400, detail="Start date must be earlier than expiration date")

    result = announcements_collection.find_one_and_update(
        {"_id": announcement_id},
        {
            "$set": {
                "message": payload.message.strip(),
                "starts_at": starts_at,
                "expires_at": expires_at,
                "updated_by": payload.teacher_username
            }
        },
        return_document=ReturnDocument.AFTER
    )

    if not result:
        raise HTTPException(status_code=404, detail="Announcement not found")

    return serialize_announcement(result)


@router.delete("/{announcement_id}", response_model=Dict[str, str])
def delete_announcement(announcement_id: str, teacher_username: str) -> Dict[str, str]:
    """Delete an announcement."""
    require_signed_in_user(teacher_username)
    result = announcements_collection.delete_one({"_id": announcement_id})

    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Announcement not found")

    return {"message": "Announcement deleted"}