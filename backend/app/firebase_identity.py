"""Firebase Admin initialization and ID-token verification."""
from pathlib import Path
from threading import Lock

import firebase_admin
from firebase_admin import auth as firebase_auth
from firebase_admin import credentials
from firebase_admin.exceptions import FirebaseError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings
from .db import connection

_APP_NAME = "travelingfox"
_LOCK = Lock()
bearer = HTTPBearer(auto_error=False)


class FirebaseNotConfigured(RuntimeError):
    pass


class FirebaseTokenInvalid(RuntimeError):
    pass


class FirebaseVerificationUnavailable(RuntimeError):
    pass


def _get_app():
    try:
        return firebase_admin.get_app(_APP_NAME)
    except ValueError:
        pass

    if not settings.firebase_project_id:
        raise FirebaseNotConfigured("Set FIREBASE_PROJECT_ID and Firebase Admin credentials.")

    with _LOCK:
        try:
            return firebase_admin.get_app(_APP_NAME)
        except ValueError:
            service_account_path = settings.firebase_service_account_file
            try:
                if service_account_path:
                    path = Path(service_account_path).expanduser().resolve()
                    if not path.is_file():
                        raise FirebaseNotConfigured("The configured Firebase service-account file is unavailable.")
                    credential = credentials.Certificate(str(path))
                else:
                    # Production on Google Cloud can use Application Default
                    # Credentials; local development normally uses the private file.
                    credential = credentials.ApplicationDefault()
                return firebase_admin.initialize_app(
                    credential,
                    {"projectId": settings.firebase_project_id},
                    name=_APP_NAME,
                )
            except FirebaseNotConfigured:
                raise
            except Exception as exc:
                raise FirebaseNotConfigured("Firebase Admin credentials could not be loaded.") from exc


def verify_firebase_id_token(token: str) -> dict:
    try:
        decoded = firebase_auth.verify_id_token(token, app=_get_app(), check_revoked=True, clock_skew_seconds=60)
    except FirebaseNotConfigured:
        raise
    except (firebase_auth.InvalidIdTokenError, firebase_auth.ExpiredIdTokenError,
            firebase_auth.RevokedIdTokenError, firebase_auth.UserDisabledError, ValueError) as exc:
        raise FirebaseTokenInvalid("The Firebase ID token is invalid or expired.") from exc
    except (FirebaseError, OSError) as exc:
        # Certificate fetches and Auth API outages are server-side availability
        # failures; report a retryable 503 instead of telling users to re-login.
        raise FirebaseVerificationUnavailable("Firebase token verification is temporarily unavailable.") from exc
    if not isinstance(decoded, dict) or not decoded.get("uid"):
        raise FirebaseTokenInvalid("The Firebase ID token is invalid or expired.")
    return decoded


def verify_firebase_session_cookie(token: str) -> dict:
    try:
        decoded = firebase_auth.verify_session_cookie(token, app=_get_app(), check_revoked=True)
    except FirebaseNotConfigured:
        raise
    except (firebase_auth.InvalidSessionCookieError, firebase_auth.ExpiredSessionCookieError,
            firebase_auth.RevokedSessionCookieError, firebase_auth.UserDisabledError, ValueError) as exc:
        raise FirebaseTokenInvalid("The Firebase session is invalid or expired.") from exc
    except (FirebaseError, OSError) as exc:
        raise FirebaseVerificationUnavailable("Firebase token verification is temporarily unavailable.") from exc
    if not isinstance(decoded, dict) or not decoded.get("uid"):
        raise FirebaseTokenInvalid("The Firebase session is invalid or expired.")
    return decoded


def get_firebase_identity(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    request: Request = None,
) -> dict:
    token = None
    is_cookie = False
    if credentials is not None:
        token = credentials.credentials
    elif request is not None:
        token = request.cookies.get("session_token") or request.headers.get("x-session-token")
        is_cookie = bool(request.cookies.get("session_token"))

    if not token:
        raise HTTPException(status_code=401, detail="Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    try:
        decoded = verify_firebase_session_cookie(token) if is_cookie else verify_firebase_id_token(token)
        decoded["_raw_token"] = token
        return decoded
    except FirebaseNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except FirebaseTokenInvalid as exc:
        raise HTTPException(status_code=401, detail="Firebase session is invalid or expired. Sign in again.", headers={"WWW-Authenticate": "Bearer"}) from exc
    except FirebaseVerificationUnavailable as exc:
        raise HTTPException(status_code=503, detail="Could not verify the Firebase session right now. Please retry.") from exc


def get_verified_firebase_identity(identity: dict = Depends(get_firebase_identity)) -> dict:
    if not identity.get("email"):
        raise HTTPException(status_code=401, detail="Firebase session does not include an email address.")
    if identity.get("email_verified") is not True:
        raise HTTPException(status_code=403, detail="Verify your email address in Firebase before continuing.")
    return identity


def public_user(row: dict, identity: dict) -> dict:
    return {
        "id": row["id"],
        "display_name": row["display_name"],
        "email": row["email"],
        "profile_image_url": row.get("profile_image_url"),
        "onboarding_complete": row["onboarding_complete"],
        "is_demo": row.get("is_demo", False),
        # This flag comes from the verified Firebase token, never the database.
        "email_verified": identity.get("email_verified") is True,
        "created_at": row.get("created_at"),
    }


def get_current_user(identity: dict = Depends(get_verified_firebase_identity)) -> dict:
    try:
        with connection() as conn:
            row = conn.execute("""
              SELECT id,display_name,email,profile_image_url,onboarding_complete,is_demo,created_at
              FROM public.users WHERE firebase_uid=%s AND is_demo=FALSE
            """, (identity["uid"],)).fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable while loading the Firebase profile.") from exc
    if not row:
        raise HTTPException(status_code=403, detail="Firebase email is verified, but the travelingFox profile is not linked yet. Complete account setup.")
    return public_user(row, identity)


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    request: Request = None,
) -> dict | None:
    has_cookie = request is not None and bool(request.cookies.get("session_token") or request.headers.get("x-session-token"))
    if credentials is None and not has_cookie:
        return None
    if credentials is not None:
        identity = get_firebase_identity(credentials)
    else:
        identity = get_firebase_identity(None, request=request)
    identity = get_verified_firebase_identity(identity)
    return get_current_user(identity)
