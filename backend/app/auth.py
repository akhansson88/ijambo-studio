from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from firebase_admin import auth as fb_auth

from .firebase_store import get_store
from .models import UserProfile

logger = logging.getLogger(__name__)


@dataclass
class AuthenticatedUser:
    uid: str
    email: str
    display_name: str
    profile: UserProfile


def get_current_user(request: Request) -> AuthenticatedUser:
    """
    Verify Firebase Auth ID token from Authorization: Bearer <id_token>
    (or ?token=<id_token> for EventSource SSE streams).
    """
    auth_header = request.headers.get("Authorization", "")
    token = ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
    elif request.query_params.get("token"):
        token = request.query_params.get("token", "").strip()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Firebase authentication token.",
        )

    store = get_store()
    if not store.is_firebase:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Firebase authentication backend is not initialized.",
        )

    try:
        decoded = fb_auth.verify_id_token(token)
    except Exception as exc:
        logger.warning("Firebase token verification failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token. Please sign in again.",
        )

    uid = decoded.get("uid")
    email = decoded.get("email", "")
    name = decoded.get("name", "")
    if not uid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication payload.",
        )

    profile = store.get_or_create_user(uid=uid, email=email, display_name=name)
    return AuthenticatedUser(
        uid=uid,
        email=profile.email,
        display_name=profile.display_name,
        profile=profile,
    )


def get_optional_user(request: Request) -> Optional[AuthenticatedUser]:
    auth_header = request.headers.get("Authorization", "")
    token = request.query_params.get("token", "")
    if not auth_header and not token:
        return None
    try:
        return get_current_user(request)
    except HTTPException:
        return None
