import asyncio
import re
import json
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.responses import FileResponse

from .auth import get_current_user, get_optional_user
from .config import settings
from .db import connection
from .fare_estimates import (
    build_suggested_transit_plans,
    metered_auto_estimate,
    metered_taxi_estimate,
    pune_bus_stage_fare,
)
from .pmpml_gtfs import pmpml_route_estimate
from .firebase_identity import get_verified_firebase_identity, public_user as firebase_public_user, _get_app as get_firebase_admin_app
from .places import get_place, get_places_by_ids, search_places
from .routing import get_route, get_route_sync
from .schemas import (FriendRequest, FriendResponseRequest, PlaceVisitRequest, PreferencesRequest,
                      ProfileRequest, RouteFindRequest, RouteRequest, TripCreateRequest, TripReactionRequest, TripUpdateRequest)
from .spatial import distance_to_route, haversine
from .schemas import FirebaseProfileRequest

app = FastAPI(title="travelingFox API", version="0.1.0")
UPLOAD_ROOT = Path(__file__).resolve().parents[1] / "uploads"
TRIP_PHOTO_ROOT = UPLOAD_ROOT / "trip-photos"
TRIP_PHOTO_ROOT.mkdir(parents=True, exist_ok=True)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        settings.frontend_origin,
        # Vite may fall back to higher ports when 5173/5174 are occupied.
        "http://localhost:5173", "http://localhost:5174", "http://localhost:5175",
        "http://localhost:5176", "http://localhost:5177",
        "http://127.0.0.1:5173", "http://127.0.0.1:5174", "http://127.0.0.1:5175",
        "http://127.0.0.1:5176", "http://127.0.0.1:5177",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)


@app.get("/api/health")
def health():
    try:
        from .db import connection
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS count FROM public.places")
            count = cur.fetchone()["count"]
        return {"status": "ok", "database": "connected", "places": count}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc


@app.get("/api/health/config")
def database_config_health():
    """Expose only non-secret database configuration diagnostics."""
    return {
        "database_password_configured": settings.database_password_present,
        "database_url_source": settings.database_url_source,
    }


@app.get("/api/places")
def places(q: str = "", category: str = "", tag: str = "", personalized: bool = True, limit: int = Query(100, ge=1, le=5000), user: dict | None = Depends(get_optional_user)):
    preferred = None
    if user and not category and personalized:
        try:
            with connection() as conn:
                preferred = [row["category"] for row in conn.execute("SELECT category FROM public.user_interest_categories WHERE user_id=%s", (user["id"],)).fetchall()]
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc
        if not preferred:
            preferred = None
    return search_places(q, category, limit=limit, tag=tag, preferred_categories=preferred)


@app.get("/api/places/nearest")
def nearest_place(lat: float = Query(..., ge=-90, le=90), lon: float = Query(..., ge=-180, le=180)):
    try:
        with connection() as conn:
            row = conn.execute("""
              SELECT id, name, category, latitude, longitude, address,
                (6371000 * acos(least(1.0, greatest(-1.0, cos(radians(%s)) * cos(radians(latitude)) * cos(radians(longitude) - radians(%s)) + sin(radians(%s)) * sin(radians(latitude)))))) AS distance_meters
              FROM public.places
              ORDER BY distance_meters LIMIT 1
            """, (lat, lon, lat)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="No places found.")
            return dict(row)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc


@app.get("/api/places/{place_id}")
def place_detail(place_id: str):
    return get_place(place_id)


@app.get("/api/images/status")
def image_status():
    try:
        from .db import connection
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""
              SELECT COUNT(*) FILTER (WHERE i.place_id IS NOT NULL) AS verified_places,
                     COUNT(*) FILTER (WHERE (p.source_tags ? 'image' OR p.source_tags ? 'wikimedia_commons' OR p.source_tags ? 'wikidata') AND i.place_id IS NULL) AS unresolved_places,
                     COUNT(*) FILTER (WHERE p.source_tags ? 'image') AS image_tag_places,
                     COUNT(*) FILTER (WHERE p.source_tags ? 'wikimedia_commons') AS commons_tag_places,
                     COUNT(*) FILTER (WHERE p.source_tags ? 'wikidata') AS wikidata_tag_places
              FROM public.places p
              LEFT JOIN (SELECT DISTINCT place_id FROM public.place_images WHERE verification_status='verified' AND verified_at IS NOT NULL) i ON i.place_id=p.id
            """)
            return dict(cur.fetchone())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Photo metadata unavailable. Apply the non-destructive image migration after checking the database: {exc}") from exc


@app.post("/api/auth/profile")
def sync_firebase_profile(
    body: FirebaseProfileRequest,
    identity: dict = Depends(get_verified_firebase_identity),
    response: Response = None,
):
    """Create or link the PostgreSQL profile for a verified Firebase identity."""
    uid = str(identity["uid"])
    email = str(identity.get("email") or "").strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(status_code=401, detail="Firebase session does not include a valid email address.")
    proposed_name = (body.display_name or identity.get("name") or email.partition("@")[0]).strip()
    if len(proposed_name) < 2:
        proposed_name = "Traveler"
    proposed_name = proposed_name[:80]

    try:
        with connection() as conn:
            row = conn.execute("""
              SELECT id,display_name,email,profile_image_url,onboarding_complete,is_demo,created_at
              FROM public.users WHERE firebase_uid=%s FOR UPDATE
            """, (uid,)).fetchone()
            if row and row["is_demo"]:
                raise HTTPException(status_code=409, detail="This identity cannot be linked to a demo profile.")
            if row:
                conn.execute("UPDATE public.users SET email=%s,email_verified=TRUE WHERE id=%s", (email, row["id"]))
            else:
                # A verified Firebase email may claim its existing travelingFox
                # profile. The legacy database verification flag is not used.
                row = conn.execute("""
                  SELECT id,display_name,email,profile_image_url,onboarding_complete,is_demo,created_at,firebase_uid
                  FROM public.users WHERE LOWER(email)=LOWER(%s) FOR UPDATE
                """, (email,)).fetchone()
                if row and row["is_demo"]:
                    raise HTTPException(status_code=409, detail="This email is reserved for a demo profile.")
                if row and row.get("firebase_uid") not in (None, uid):
                    raise HTTPException(status_code=409, detail="This travelingFox profile is linked to another sign-in identity.")
                if row:
                    conn.execute("UPDATE public.users SET firebase_uid=%s,email=%s,email_verified=TRUE WHERE id=%s", (uid, email, row["id"]))
                else:
                    row = conn.execute("""
                      INSERT INTO public.users(display_name,email,password_hash,email_verified,firebase_uid)
                      VALUES (%s,%s,NULL,TRUE,%s)
                      RETURNING id,display_name,email,profile_image_url,onboarding_complete,is_demo,created_at
                    """, (proposed_name, email, uid)).fetchone()
            if row:
                row = conn.execute("""
                  SELECT id,display_name,email,profile_image_url,onboarding_complete,is_demo,created_at
                  FROM public.users WHERE firebase_uid=%s
                """, (uid,)).fetchone()
            conn.commit()

        return firebase_public_user(row, identity)
    except HTTPException:
        raise
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise HTTPException(status_code=409, detail="This email or Firebase identity is already linked to another profile.") from exc
        raise HTTPException(status_code=503, detail="Could not link the Firebase identity to the travelingFox profile.") from exc


@app.post("/api/auth/session")
def create_session(
    response: Response,
    identity: dict = Depends(get_verified_firebase_identity),
):
    if response is not None and identity.get("_raw_token"):
        from firebase_admin import auth as firebase_auth
        try:
            cookie = firebase_auth.create_session_cookie(
                identity["_raw_token"], expires_in=timedelta(days=5),
                app=get_firebase_admin_app(),
            )
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Could not establish a Firebase session. Sign in again.") from exc
        response.set_cookie(
            key="session_token",
            value=cookie,
            httponly=True,
            samesite="strict",
            secure=settings.session_cookie_secure,
            max_age=60 * 60 * 24 * 5,
            path="/",
        )
    return {"status": "session_active"}


@app.delete("/api/auth/session")
def clear_session(response: Response):
    if response is not None:
        response.delete_cookie("session_token", path="/", httponly=True, samesite="strict", secure=settings.session_cookie_secure)
    return {"status": "session_cleared"}


@app.get("/api/auth/me")
def current_user(user: dict = Depends(get_current_user), identity: dict = Depends(get_verified_firebase_identity)):
    return firebase_public_user(user, identity)


@app.get("/api/onboarding/categories")
def onboarding_categories():
    try:
        with connection() as conn:
            return conn.execute("SELECT category,COUNT(*) AS place_count FROM public.places WHERE category IS NOT NULL GROUP BY category ORDER BY category").fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load place categories: {exc}") from exc


@app.get("/api/me/preferences")
def get_preferences(user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            prefs = conn.execute("SELECT travel_style,preferred_pace,budget_preference FROM public.user_preferences WHERE user_id=%s", (user["id"],)).fetchone()
            categories = conn.execute("SELECT category FROM public.user_interest_categories WHERE user_id=%s ORDER BY category", (user["id"],)).fetchall()
        return {**(prefs or {}), "categories": [row["category"] for row in categories]}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load preferences: {exc}") from exc


@app.put("/api/me/preferences")
def save_preferences(body: PreferencesRequest, user: dict = Depends(get_current_user)):
    categories = list(dict.fromkeys(body.categories))
    try:
        with connection() as conn:
            with conn.transaction():
                existing = {row["category"] for row in conn.execute("SELECT DISTINCT category FROM public.places WHERE category=ANY(%s)", (categories,)).fetchall()} if categories else set()
                invalid = set(categories) - existing
                if invalid:
                    raise HTTPException(status_code=422, detail="Choose categories returned by /api/onboarding/categories.")
                conn.execute("""
                  INSERT INTO public.user_preferences(user_id,travel_style,preferred_pace,budget_preference,updated_at)
                  VALUES (%s,%s,%s,%s,NOW())
                  ON CONFLICT(user_id) DO UPDATE SET travel_style=EXCLUDED.travel_style,
                    preferred_pace=EXCLUDED.preferred_pace,budget_preference=EXCLUDED.budget_preference,updated_at=NOW()
                """, (user["id"], body.travel_style, body.preferred_pace, body.budget_preference))
                conn.execute("DELETE FROM public.user_interest_categories WHERE user_id=%s", (user["id"],))
                for category in categories:
                    conn.execute("INSERT INTO public.user_interest_categories(user_id,category) VALUES (%s,%s)", (user["id"], category))
                conn.execute("UPDATE public.users SET onboarding_complete=TRUE WHERE id=%s", (user["id"],))
            return {"categories": categories, "travel_style": body.travel_style, "preferred_pace": body.preferred_pace, "budget_preference": body.budget_preference}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not save preferences: {exc}") from exc


@app.patch("/api/me")
def update_profile(body: ProfileRequest, user: dict = Depends(get_current_user), identity: dict = Depends(get_verified_firebase_identity)):
    try:
        with connection() as conn:
            row = conn.execute("""
              UPDATE public.users SET display_name=%s,profile_image_url=%s WHERE id=%s
              RETURNING id,display_name,email,profile_image_url,onboarding_complete,is_demo,created_at
            """, (body.display_name.strip(), body.profile_image_url, user["id"])).fetchone()
            conn.commit()
        return firebase_public_user(row, identity)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not update profile: {exc}") from exc


@app.get("/api/me/saved")
def saved_places(user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            return conn.execute("""
              SELECT p.id::text AS id,p.name,p.name_local,p.category,p.latitude,p.longitude,p.address,
                     p.opening_hours,p.website,p.phone,COALESCE(p.tags,ARRAY[]::text[]) AS tags,
                     CASE WHEN i.id IS NULL THEN NULL ELSE json_build_object('url',i.image_url,'source',i.source,
                       'attribution',i.attribution,'license',i.license,'license_url',i.license_url) END AS image,
                     s.created_at AS saved_at
              FROM public.saved_places s JOIN public.places p ON p.id=s.place_id
              LEFT JOIN public.place_images i ON i.place_id=p.id AND i.is_primary
                AND i.verification_status='verified' AND i.verified_at IS NOT NULL
              WHERE s.user_id=%s ORDER BY s.created_at DESC
            """, (user["id"],)).fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load saved places: {exc}") from exc


@app.post("/api/me/saved/{place_id}", status_code=201)
def save_place(place_id: str, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            result = conn.execute("""
              INSERT INTO public.saved_places(user_id,place_id)
              SELECT %s,id FROM public.places WHERE id::text=%s
              ON CONFLICT(user_id,place_id) DO NOTHING RETURNING place_id::text AS id
            """, (user["id"], place_id)).fetchone()
            if not result:
                exists = conn.execute("SELECT 1 FROM public.places WHERE id::text=%s", (place_id,)).fetchone()
                if not exists:
                    raise HTTPException(status_code=404, detail="Place not found.")
            conn.commit()
        return {"saved": True, "place_id": place_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not save place: {exc}") from exc


@app.delete("/api/me/saved/{place_id}")
def unsave_place(place_id: str, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            conn.execute("DELETE FROM public.saved_places WHERE user_id=%s AND place_id::text=%s", (user["id"], place_id))
            conn.commit()
        return {"saved": False, "place_id": place_id}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not remove saved place: {exc}") from exc


@app.get("/api/me/visits")
def my_visits(user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            return conn.execute("""
              SELECT v.id,p.id::text AS place_id,p.name,p.category,p.latitude,p.longitude,v.visit_date,v.notes,v.created_at
              FROM public.place_visits v JOIN public.places p ON p.id=v.place_id
              WHERE v.user_id=%s ORDER BY v.visit_date DESC NULLS LAST,v.created_at DESC
            """, (user["id"],)).fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load visits: {exc}") from exc


@app.post("/api/places/{place_id}/visits", status_code=201)
def add_visit(place_id: str, body: PlaceVisitRequest, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            row = conn.execute("""
              INSERT INTO public.place_visits(user_id,place_id,visit_date,notes)
              SELECT %s,id,%s,%s FROM public.places WHERE id::text=%s
              RETURNING id,place_id::text AS place_id,visit_date,notes,created_at
            """, (user["id"], body.visit_date, body.notes, place_id)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Place not found.")
            conn.commit()
        return row
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not record visit: {exc}") from exc


def _mode_human_label(mode: str | None) -> str:
    return {
        "bus": "PMPML bus",
        "pmpml_bus": "PMPML bus",
        "metro": "Pune Metro",
        "auto": "Auto rickshaw",
        "metered_auto": "Metered auto",
        "taxi": "Cab / taxi",
        "cab": "Cab / taxi",
        "metered_taxi": "Metered taxi",
        "walk": "Walk",
        "bike": "Two-wheeler",
        "car": "Car",
        "multi_modal": "Bus + Metro",
    }.get((mode or "").lower(), mode or "Transit")


def _build_leg_instruction(leg: dict) -> str:
    notes = (leg.get("notes") or "").strip()
    if notes:
        return notes
    mode_label = _mode_human_label(leg.get("mode"))
    fare = float(leg.get("cost_inr") or 0)
    from_name = leg.get("from_name") or "Start"
    to_name = leg.get("to_name") or "Next stop"
    route_no = (leg.get("route_number") or "").strip()
    route_part = f" ({route_no})" if route_no else ""
    return f"Take {mode_label}{route_part} from {from_name} (₹{int(round(fare))} fare) to reach {to_name}"


def _normalize_trip_row(row: dict) -> dict:
    """Guarantee a consistent, non-null route schema for every trip card & matcher result."""
    item = dict(row)
    stops = list(item.get("stops") or [])

    # Ensure distance, duration, and geometry are never null when stops exist
    dist_m = item.get("route_distance_meters")
    dur_s = item.get("route_duration_seconds")
    geom = item.get("route_geometry")
    if (dist_m is None or float(dist_m) <= 0) and len(stops) >= 2:
        total_m = 0.0
        coords = []
        for idx, stop in enumerate(stops):
            lat = stop.get("latitude")
            lon = stop.get("longitude")
            if lat is not None and lon is not None:
                coords.append([float(lon), float(lat)])
                if idx > 0 and stops[idx - 1].get("latitude") is not None:
                    prev = stops[idx - 1]
                    total_m += haversine(
                        (float(prev["longitude"]), float(prev["latitude"])),
                        (float(lon), float(lat)),
                    ) * 1.25
        dist_m = round(max(500.0, total_m), 1)
        if not geom or not isinstance(geom, dict) or len(geom.get("coordinates") or []) < 2:
            if len(coords) >= 2:
                geom = {"type": "LineString", "coordinates": coords}
    if dist_m is not None:
        item["route_distance_meters"] = float(dist_m)
    if (dur_s is None or float(dur_s) <= 0) and item.get("route_distance_meters"):
        # Realistic Pune city transit/road speed (~22 km/h)
        item["route_duration_seconds"] = round(float(item["route_distance_meters"]) / 6.1, 1)
    elif dur_s is not None:
        item["route_duration_seconds"] = float(dur_s)
    if geom is not None:
        item["route_geometry"] = geom

    # Normalize legs so every shared route has uniform step-by-step transport navigation
    raw_legs = list(item.get("legs") or [])
    if not raw_legs and len(stops) >= 2:
        default_mode = "auto" if item.get("transport_mode") == "metered_auto" else "taxi" if item.get("transport_mode") == "metered_taxi" else "bus"
        est_total = item.get("estimated_transport_cost_inr")
        per_leg_default = None
        if est_total is not None and float(est_total) > 0:
            per_leg_default = round(float(est_total) / (len(stops) - 1))
        for idx, (a, b) in enumerate(zip(stops, stops[1:])):
            seg_km = 2.5
            if a.get("latitude") is not None and b.get("latitude") is not None:
                seg_km = max(0.4, haversine((float(a["longitude"]), float(a["latitude"])), (float(b["longitude"]), float(b["latitude"]))) * 1.25 / 1000.0)
            fare = per_leg_default if per_leg_default is not None else pune_bus_stage_fare(seg_km)
            raw_legs.append({
                "from_place_id": a.get("id"),
                "to_place_id": b.get("id"),
                "from_name": a.get("name") or f"Stop {idx + 1}",
                "to_name": b.get("name") or f"Stop {idx + 2}",
                "mode": default_mode,
                "cost_inr": fare,
                "distance_km": round(seg_km, 2),
                "duration_minutes": max(5, round(seg_km * 3.2)),
                "notes": f"Take {_mode_human_label(default_mode)} from {a.get('name')} to {b.get('name')} (~{seg_km:.1f} km, ₹{fare} fare)",
            })

    normalized_legs = []
    for leg in raw_legs:
        l_copy = dict(leg)
        l_copy["mode"] = l_copy.get("mode") or "bus"
        l_copy["cost_inr"] = float(l_copy.get("cost_inr") if l_copy.get("cost_inr") is not None else 20)
        l_copy["instruction"] = l_copy.get("instruction") or _build_leg_instruction(l_copy)
        if not l_copy.get("notes"):
            l_copy["notes"] = l_copy["instruction"]
        normalized_legs.append(l_copy)
    item["legs"] = normalized_legs

    # Normalize costs (zero nulls)
    legs_sum = sum(float(l.get("cost_inr") or 0) for l in normalized_legs) if normalized_legs else 0.0
    other_cost = float(item.get("other_costs_inr") or 0.0)
    item["other_costs_inr"] = other_cost

    est_cost = item.get("estimated_transport_cost_inr")
    if est_cost is None:
        if legs_sum > 0:
            est_cost = legs_sum
        elif item.get("route_distance_meters"):
            est_cost = float(pune_bus_stage_fare(float(item["route_distance_meters"]) / 1000.0))
        else:
            est_cost = 0.0
    else:
        est_cost = float(est_cost)
    item["estimated_transport_cost_inr"] = est_cost

    if item.get("actual_transport_cost_inr") is not None:
        item["actual_transport_cost_inr"] = float(item["actual_transport_cost_inr"])

    if not item.get("transport_mode"):
        modes = {l.get("mode") for l in normalized_legs}
        if len(modes) > 1:
            item["transport_mode"] = "multi_modal"
        elif modes == {"auto"}:
            item["transport_mode"] = "metered_auto"
        elif modes == {"taxi"} or modes == {"cab"}:
            item["transport_mode"] = "metered_taxi"
        else:
            item["transport_mode"] = "pmpml_bus"

    effective_transport = item["actual_transport_cost_inr"] if item.get("actual_transport_cost_inr") is not None else est_cost
    item["total_cost_inr"] = round(effective_transport + other_cost, 2)
    if not item.get("description"):
        dist_km = round(float(item.get("route_distance_meters") or 0) / 1000.0, 1)
        item["description"] = f"Pune route ({dist_km} km, est. ₹{int(round(item['total_cost_inr']))}) with {len(normalized_legs)} transit step(s)."
    return item


def _normalize_trip_rows(rows: list[dict]) -> list[dict]:
    return [_normalize_trip_row(row) for row in rows]


def trip_select_sql(where: str) -> str:
    # `where` is a source-code constant at every call site, never request input.
    return f"""
      SELECT t.id,t.owner_id,t.title,t.description,t.status,t.visibility,t.created_at,t.updated_at,
             t.route_geometry,t.route_distance_meters,t.route_duration_seconds,
             t.transport_mode,t.estimated_transport_cost_inr,t.actual_transport_cost_inr,
             t.other_costs_inr,t.fare_estimate_source,COALESCE(t.legs, '[]'::jsonb) AS legs,
             u.display_name AS owner_name,u.is_demo,
             (SELECT COUNT(*) FROM public.trip_likes l WHERE l.trip_id=t.id) AS like_count,
             EXISTS(SELECT 1 FROM public.trip_likes l WHERE l.trip_id=t.id AND l.user_id=%s) AS liked_by_me,
             (SELECT json_build_object('heart',COUNT(*) FILTER (WHERE r.reaction='heart'),'fire',COUNT(*) FILTER (WHERE r.reaction='fire'),'clap',COUNT(*) FILTER (WHERE r.reaction='clap'))
                FROM public.trip_reactions r WHERE r.trip_id=t.id) AS reactions,
             (SELECT r.reaction FROM public.trip_reactions r WHERE r.trip_id=t.id AND r.user_id=%s) AS my_reaction,
             COALESCE((SELECT json_agg(json_build_object('id',ph.id,'url','/api/trips/'||ph.trip_id||'/photos/'||ph.id||'/content','content_type',ph.content_type,'caption',ph.caption,'attribution',uploader.display_name,'license',ph.license,'created_at',ph.created_at) ORDER BY ph.created_at)
                FROM public.trip_photos ph JOIN public.users uploader ON uploader.id=ph.owner_id WHERE ph.trip_id=t.id),'[]'::json) AS photos,
             COALESCE((SELECT json_agg(json_build_object(
               'id',p.id::text,'name',p.name,'category',p.category,'latitude',p.latitude,'longitude',p.longitude,
               'stop_order',s.stop_order,'stop_type',s.stop_type
             ) ORDER BY s.stop_order)
             FROM public.trip_stops s JOIN public.places p ON p.id=s.place_id WHERE s.trip_id=t.id),'[]'::json) AS stops
      FROM public.trips t JOIN public.users u ON u.id=t.owner_id
      WHERE {where}
      ORDER BY t.created_at DESC,t.id DESC
    """


def can_view_friend_trip(conn, trip_id: int, user_id: int) -> bool:
    row = conn.execute("""
      SELECT 1 FROM public.trips t JOIN public.users owner ON owner.id=t.owner_id
      WHERE t.id=%s AND (
        t.owner_id=%s OR
        (t.status <> 'wishlisted' AND t.visibility='public') OR
        (t.status <> 'wishlisted' AND t.visibility='followers' AND EXISTS(
          SELECT 1 FROM public.user_follows uf WHERE uf.follower_id=%s AND uf.following_id=t.owner_id
        )) OR
        (t.status <> 'wishlisted' AND t.visibility='friends' AND EXISTS(
          SELECT 1 FROM public.friendships f WHERE f.status='accepted'
            AND ((f.requester_id=%s AND f.recipient_id=t.owner_id) OR (f.recipient_id=%s AND f.requester_id=t.owner_id))
        ))
      )
    """, (trip_id,user_id,user_id,user_id,user_id)).fetchone()
    return bool(row)


def valid_route_photo(content_type: str, image: bytes) -> bool:
    signatures = {
      "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
      "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
      "image/webp": lambda data: len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    return content_type in signatures and signatures[content_type](image)


@app.get("/api/friends/feed")
def friends_feed(user: dict = Depends(get_current_user)):
    where = """
      (t.status IN ('planned','completed') AND t.visibility IN ('friends','public') AND EXISTS(
        SELECT 1 FROM public.friendships f WHERE f.status='accepted'
          AND ((f.requester_id=%s AND f.recipient_id=t.owner_id) OR (f.recipient_id=%s AND f.requester_id=t.owner_id))
      ))
    """
    try:
        with connection() as conn:
            return _normalize_trip_rows(conn.execute(trip_select_sql(where), (user["id"], user["id"], user["id"], user["id"])).fetchall())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load Friends feed: {exc}") from exc


@app.get("/api/community/routes")
def community_routes(user: dict = Depends(get_current_user)):
    where = """
      (t.status IN ('planned','completed') AND (
        t.visibility='public' OR (t.owner_id=%s AND t.visibility IN ('followers','friends')) OR
        (t.visibility='followers' AND EXISTS(SELECT 1 FROM public.user_follows uf WHERE uf.follower_id=%s AND uf.following_id=t.owner_id)) OR
        (t.visibility='friends' AND EXISTS(SELECT 1 FROM public.friendships f WHERE f.status='accepted' AND ((f.requester_id=%s AND f.recipient_id=t.owner_id) OR (f.recipient_id=%s AND f.requester_id=t.owner_id))))
      ))
    """
    try:
        with connection() as conn:
            return _normalize_trip_rows(conn.execute(trip_select_sql(where), (user["id"], user["id"], user["id"], user["id"], user["id"], user["id"])).fetchall())
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not load community routes.") from exc


@app.get("/api/community/people")
def community_people(q: str = Query(default="", max_length=80), user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            return conn.execute("""
              SELECT u.id,u.display_name,u.profile_image_url,u.is_demo,
                EXISTS(SELECT 1 FROM public.user_follows uf WHERE uf.follower_id=%s AND uf.following_id=u.id) AS following,
                (SELECT COUNT(*) FROM public.user_follows uf WHERE uf.following_id=u.id) AS follower_count,
                (SELECT COUNT(*) FROM public.trips t WHERE t.owner_id=u.id AND t.status IN ('planned','completed') AND t.visibility IN ('public','followers')) AS route_count,
                p.travel_style,p.preferred_pace
              FROM public.users u
              LEFT JOIN public.user_preferences p ON p.user_id=u.id
              WHERE u.id<>%s AND LOWER(u.email)<>LOWER(%s) AND (%s='' OR u.display_name ILIKE %s)
              ORDER BY following DESC, route_count DESC, u.is_demo ASC, u.display_name LIMIT 40
            """, (user["id"],user["id"],user["email"],q.strip(),f"%{q.strip()}%")).fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not search community members.") from exc


@app.post("/api/community/people/{person_id}/follow", status_code=201)
def follow_person(person_id: int, user: dict = Depends(get_current_user)):
    if person_id == user["id"]:
        raise HTTPException(status_code=422, detail="You cannot follow yourself.")
    try:
        with connection() as conn:
            target = conn.execute("SELECT id FROM public.users WHERE id=%s", (person_id,)).fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="Member not found.")
            conn.execute("INSERT INTO public.user_follows(follower_id,following_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (user["id"],person_id))
            conn.commit()
        return {"following": True,"user_id": person_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not follow this member.") from exc


@app.delete("/api/community/people/{person_id}/follow")
def unfollow_person(person_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            conn.execute("DELETE FROM public.user_follows WHERE follower_id=%s AND following_id=%s", (user["id"],person_id))
            conn.commit()
        return {"following": False,"user_id": person_id}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not unfollow this member.") from exc


@app.get("/api/me/social")
def my_social_network(user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            followers = conn.execute("""
              SELECT u.id,u.display_name,u.profile_image_url,u.is_demo,
                EXISTS(SELECT 1 FROM public.user_follows my_f WHERE my_f.follower_id=%s AND my_f.following_id=u.id) AS is_following
              FROM public.user_follows uf
              JOIN public.users u ON u.id=uf.follower_id
              WHERE uf.following_id=%s
              ORDER BY uf.created_at DESC
            """, (user["id"], user["id"])).fetchall()

            following = conn.execute("""
              SELECT u.id,u.display_name,u.profile_image_url,u.is_demo, TRUE AS is_following
              FROM public.user_follows uf
              JOIN public.users u ON u.id=uf.following_id
              WHERE uf.follower_id=%s
              ORDER BY uf.created_at DESC
            """, (user["id"],)).fetchall()

            return {
                "followers": followers,
                "following": following,
                "follower_count": len(followers),
                "following_count": len(following),
            }
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not load your social network.") from exc


@app.get("/api/friends/suggestions")
def friend_suggestions(user: dict = Depends(get_current_user)):
    """Return clearly labelled, non-login demo profiles with public sample routes."""
    try:
        with connection() as conn:
            return conn.execute("""
              SELECT d.id,d.display_name,p.travel_style,p.preferred_pace,
                     COALESCE(array_agg(DISTINCT c.category) FILTER (WHERE c.category IS NOT NULL),ARRAY[]::text[]) AS interests,
                     COUNT(DISTINCT t.id) AS itinerary_count
              FROM public.users d
              LEFT JOIN public.user_preferences p ON p.user_id=d.id
              LEFT JOIN public.user_interest_categories c ON c.user_id=d.id
              LEFT JOIN public.trips t ON t.owner_id=d.id AND t.visibility='public' AND t.status='planned'
              WHERE d.is_demo=TRUE AND d.id<>%s AND NOT EXISTS (
                SELECT 1 FROM public.friendships f WHERE f.status='accepted'
                  AND ((f.requester_id=%s AND f.recipient_id=d.id) OR (f.recipient_id=%s AND f.requester_id=d.id))
              )
              GROUP BY d.id,p.travel_style,p.preferred_pace
              ORDER BY d.display_name LIMIT 12
            """, (user["id"],user["id"],user["id"])).fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not load friend suggestions.") from exc


@app.post("/api/friends/suggestions/{demo_user_id}", status_code=201)
def add_demo_friend(demo_user_id: int, user: dict = Depends(get_current_user)):
    """Add a labelled demo explorer immediately so their sample trips appear in Friends."""
    if demo_user_id == user["id"]:
        raise HTTPException(status_code=422, detail="You cannot add yourself as a friend.")
    try:
        with connection() as conn:
            with conn.transaction():
                target = conn.execute("SELECT id FROM public.users WHERE id=%s AND is_demo=TRUE", (demo_user_id,)).fetchone()
                if not target:
                    raise HTTPException(status_code=404, detail="Demo profile not found.")
                pair = conn.execute("""
                  SELECT id,status FROM public.friendships
                  WHERE LEAST(requester_id,recipient_id)=LEAST(%s,%s)
                    AND GREATEST(requester_id,recipient_id)=GREATEST(%s,%s)
                """, (user["id"],demo_user_id,user["id"],demo_user_id)).fetchone()
                if pair and pair["status"] == "accepted":
                    return {"added": True,"user_id": demo_user_id}
                if pair:
                    conn.execute("UPDATE public.friendships SET requester_id=%s,recipient_id=%s,status='accepted',updated_at=NOW() WHERE id=%s", (user["id"],demo_user_id,pair["id"]))
                else:
                    conn.execute("INSERT INTO public.friendships(requester_id,recipient_id,status) VALUES (%s,%s,'accepted')", (user["id"],demo_user_id))
        return {"added": True,"user_id": demo_user_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not add the demo friend.") from exc


@app.get("/api/friends/search")
def search_friends(q: str = Query(min_length=2, max_length=80), user: dict = Depends(get_current_user)):
    term = q.strip()
    if len(term) < 2:
        return []
    try:
        with connection() as conn:
            return conn.execute("""
              SELECT u.id,u.display_name,u.profile_image_url,
                f.id AS friendship_id,f.status AS friendship_status,
                CASE WHEN f.requester_id=%s THEN TRUE ELSE FALSE END AS request_sent_by_me
              FROM public.users u LEFT JOIN public.friendships f ON
                LEAST(f.requester_id,f.recipient_id)=LEAST(u.id,%s) AND GREATEST(f.requester_id,f.recipient_id)=GREATEST(u.id,%s)
              WHERE u.id<>%s AND u.is_demo=FALSE AND (u.display_name ILIKE %s OR u.email ILIKE %s)
              ORDER BY u.display_name LIMIT 30
            """, (user["id"],user["id"],user["id"],user["id"],f"%{term}%",f"%{term}%")).fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not search accounts: {exc}") from exc


@app.get("/api/friends/requests")
def incoming_friend_requests(user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            return conn.execute("""
              SELECT f.id AS friendship_id,f.created_at,u.id AS user_id,u.display_name,u.profile_image_url
              FROM public.friendships f JOIN public.users u ON u.id=f.requester_id
              WHERE f.recipient_id=%s AND f.status='pending' ORDER BY f.created_at
            """, (user["id"],)).fetchall()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load friend requests: {exc}") from exc


@app.post("/api/friends/requests", status_code=201)
def send_friend_request(body: FriendRequest, user: dict = Depends(get_current_user)):
    if body.user_id == user["id"]:
        raise HTTPException(status_code=422, detail="You cannot add yourself as a friend.")
    try:
        with connection() as conn:
            target = conn.execute("SELECT id FROM public.users WHERE id=%s AND is_demo=FALSE", (body.user_id,)).fetchone()
            if not target:
                raise HTTPException(status_code=404, detail="Account not found.")
            pair = conn.execute("""
              SELECT id,requester_id,recipient_id,status FROM public.friendships
              WHERE LEAST(requester_id,recipient_id)=LEAST(%s,%s) AND GREATEST(requester_id,recipient_id)=GREATEST(%s,%s)
            """, (user["id"],body.user_id,user["id"],body.user_id)).fetchone()
            if pair and pair["status"] == "accepted":
                raise HTTPException(status_code=409, detail="You are already friends.")
            if pair and pair["status"] == "pending":
                if pair["recipient_id"] == user["id"]:
                    raise HTTPException(status_code=409, detail="This person already sent you a request; accept it from Requests.")
                raise HTTPException(status_code=409, detail="Friend request is already pending.")
            if pair:
                row = conn.execute("UPDATE public.friendships SET requester_id=%s,recipient_id=%s,status='pending',updated_at=NOW() WHERE id=%s RETURNING id,status", (user["id"],body.user_id,pair["id"])).fetchone()
            else:
                row = conn.execute("INSERT INTO public.friendships(requester_id,recipient_id) VALUES (%s,%s) RETURNING id,status", (user["id"],body.user_id)).fetchone()
            conn.commit()
            return row
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not send friend request: {exc}") from exc


@app.post("/api/friends/requests/{friendship_id}/respond")
def respond_friend_request(friendship_id: int, body: FriendResponseRequest, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            row = conn.execute("""
              UPDATE public.friendships SET status=%s,updated_at=NOW()
              WHERE id=%s AND recipient_id=%s AND status='pending' RETURNING id,status
            """, (body.status,friendship_id,user["id"])).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Pending friend request not found.")
            conn.commit()
            return row
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not update friend request: {exc}") from exc


@app.get("/api/trips/mine")
def my_trips(user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            return _normalize_trip_rows(conn.execute(trip_select_sql("t.owner_id=%s"), (user["id"],user["id"],user["id"])).fetchall())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not load your trips: {exc}") from exc


@app.post("/api/trips", status_code=201)
def create_trip(body: TripCreateRequest, user: dict = Depends(get_current_user)):
    if body.status == "wishlisted" and body.visibility != "private":
        raise HTTPException(status_code=422, detail="Wishlist routes must remain private until they become a planned or completed journey.")
    place_ids = list(dict.fromkeys(body.place_ids))
    if len(place_ids) != len(body.place_ids):
        raise HTTPException(status_code=422, detail="Each place can only appear once in a trip.")
    if body.legs and len(body.legs) != len(place_ids) - 1:
        raise HTTPException(status_code=422, detail="Add exactly one transport step for each adjacent pair of route stops.")
    if body.legs and any(
        leg.from_place_id != place_ids[index] or leg.to_place_id != place_ids[index + 1]
        for index, leg in enumerate(body.legs)
    ):
        raise HTTPException(status_code=422, detail="Each transport step must follow the selected stop order.")
    try:
        with connection() as conn:
            places_found = conn.execute("SELECT id::text AS id,name,latitude,longitude FROM public.places WHERE id::text=ANY(%s)", (place_ids,)).fetchall()
            if len(places_found) != len(place_ids):
                raise HTTPException(status_code=422, detail="One or more selected places are unavailable.")
            places_by_id = {row["id"]: row for row in places_found}
            ordered_places = [places_by_id[place_id] for place_id in place_ids]
            for place in ordered_places:
                if place["latitude"] is None or place["longitude"] is None:
                    raise HTTPException(status_code=422, detail=f"{place['name']} has no verified coordinates and cannot be used as a route stop.")
            points = [(float(place["longitude"]),float(place["latitude"])) for place in ordered_places]
            confirmed_route = get_route_sync(points)
            geometry = confirmed_route.get("geometry") or {}
            if geometry.get("type") != "LineString" or len(geometry.get("coordinates") or []) < 2:
                raise HTTPException(status_code=502, detail="The routing provider did not return a valid route between those places.")

            legs_data = [leg.model_dump() for leg in (body.legs or [])]
            if not legs_data and len(ordered_places) >= 2:
                mode_default = "auto" if body.transport_mode == "metered_auto" else "taxi" if body.transport_mode == "metered_taxi" else "bus"
                total_km = max(0.5, float(confirmed_route["distance_meters"]) / 1000.0)
                per_leg_est = body.estimated_transport_cost_inr / (len(ordered_places) - 1) if body.estimated_transport_cost_inr is not None else None
                for idx, (a, b) in enumerate(zip(ordered_places, ordered_places[1:])):
                    seg_km = max(0.5, total_km / (len(ordered_places) - 1))
                    fare = round(per_leg_est, 2) if per_leg_est is not None else float(pune_bus_stage_fare(seg_km))
                    legs_data.append({
                        "from_place_id": a["id"],
                        "to_place_id": b["id"],
                        "from_name": a["name"],
                        "to_name": b["name"],
                        "mode": mode_default,
                        "cost_inr": fare,
                        "distance_km": round(seg_km, 2),
                        "notes": f"Take {_mode_human_label(mode_default)} from {a['name']} to {b['name']} (~{seg_km:.1f} km, ₹{int(round(fare))} fare)",
                    })
            for leg in legs_data:
                if not leg.get("instruction"):
                    leg["instruction"] = _build_leg_instruction(leg)
            legs_cost = sum(float(leg.get("cost_inr") or 0) for leg in legs_data) if legs_data else 0.0
            estimated_cost = body.estimated_transport_cost_inr if body.estimated_transport_cost_inr is not None else legs_cost
            actual_cost = body.actual_transport_cost_inr if body.actual_transport_cost_inr is not None else (legs_cost if body.status == "completed" and legs_data else None)
            transport_mode = body.transport_mode or ("multi_modal" if len({l.get("mode") for l in legs_data}) > 1 else "pmpml_bus")
            other_costs = float(body.other_costs_inr or 0)
            fare_source = body.fare_estimate_source or "Traveler multi-leg route estimate"

            with conn.transaction():
                trip = conn.execute("""
                  INSERT INTO public.trips(
                    owner_id,title,description,visibility,status,start_place_id,end_place_id,
                    transport_mode,estimated_transport_cost_inr,actual_transport_cost_inr,
                    other_costs_inr,fare_estimate_source,route_geometry,route_distance_meters,route_duration_seconds,
                    legs
                  )
                  SELECT %s,%s,%s,%s,%s,start_place.id,end_place.id,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb
                  FROM public.places start_place,public.places end_place
                  WHERE start_place.id::text=%s AND end_place.id::text=%s
                  RETURNING id
                """, (
                    user["id"],body.title.strip(),body.description,body.visibility,body.status,
                    transport_mode,estimated_cost,actual_cost,
                    other_costs,fare_source,json.dumps(geometry),confirmed_route["distance_meters"],confirmed_route["duration_seconds"],
                    json.dumps(legs_data),place_ids[0],place_ids[-1]
                )).fetchone()
                for index, place_id in enumerate(place_ids):
                    stop_type = "start" if index == 0 else "end" if index == len(place_ids)-1 else "intermediate"
                    conn.execute("""
                      INSERT INTO public.trip_stops(trip_id,place_id,stop_order,stop_type)
                      SELECT %s,id,%s,%s FROM public.places WHERE id::text=%s
                    """, (trip["id"],index,stop_type,place_id))
            return {
                "id": trip["id"],"title": body.title,"status":body.status,
                "visibility":body.visibility,"place_ids":place_ids,
                "transport_mode":transport_mode,
                "estimated_transport_cost_inr":estimated_cost,
                "actual_transport_cost_inr":actual_cost,
                "other_costs_inr":other_costs,
                "total_cost_inr": round((actual_cost if actual_cost is not None else estimated_cost) + other_costs, 2),
                "fare_estimate_source": fare_source,
                "legs": legs_data,
                "route_geometry":geometry,"route_distance_meters":confirmed_route["distance_meters"],
                "route_duration_seconds":confirmed_route["duration_seconds"],
            }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not create trip: {exc}") from exc


@app.patch("/api/trips/{trip_id}")
@app.put("/api/trips/{trip_id}")
def update_my_trip(trip_id: int, body: TripUpdateRequest, user: dict = Depends(get_current_user)):
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide trip details or cost to update.")
    try:
        with connection() as conn:
            existing = conn.execute("SELECT id,owner_id FROM public.trips WHERE id=%s AND owner_id=%s", (trip_id, user["id"])).fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Your trip was not found.")

            with conn.transaction():
                if body.place_ids is not None:
                    place_ids = list(dict.fromkeys(body.place_ids))
                    if len(place_ids) != len(body.place_ids):
                        raise HTTPException(status_code=422, detail="Each place can only appear once in a trip.")
                    places_found = conn.execute("SELECT id::text AS id,name,latitude,longitude FROM public.places WHERE id::text=ANY(%s)", (place_ids,)).fetchall()
                    if len(places_found) != len(place_ids):
                        raise HTTPException(status_code=422, detail="One or more selected places are unavailable.")
                    places_by_id = {row["id"]: row for row in places_found}
                    ordered_places = [places_by_id[p_id] for p_id in place_ids]
                    for place in ordered_places:
                        if place["latitude"] is None or place["longitude"] is None:
                            raise HTTPException(status_code=422, detail=f"{place['name']} has no verified coordinates and cannot be used as a route stop.")
                    points = [(float(p["longitude"]), float(p["latitude"])) for p in ordered_places]
                    confirmed_route = get_route_sync(points)
                    geometry = confirmed_route.get("geometry") or {}

                    conn.execute("""
                      UPDATE public.trips SET
                        start_place_id=start_p.id,
                        end_place_id=end_p.id,
                        route_geometry=%s::jsonb,
                        route_distance_meters=%s,
                        route_duration_seconds=%s
                      FROM public.places start_p, public.places end_p
                      WHERE public.trips.id=%s AND start_p.id::text=%s AND end_p.id::text=%s
                    """, (json.dumps(geometry), confirmed_route["distance_meters"], confirmed_route["duration_seconds"], trip_id, place_ids[0], place_ids[-1]))

                    conn.execute("DELETE FROM public.trip_stops WHERE trip_id=%s", (trip_id,))
                    for index, p_id in enumerate(place_ids):
                        stop_type = "start" if index == 0 else "end" if index == len(place_ids)-1 else "intermediate"
                        conn.execute("""
                          INSERT INTO public.trip_stops(trip_id,place_id,stop_order,stop_type)
                          SELECT %s,id,%s,%s FROM public.places WHERE id::text=%s
                        """, (trip_id, index, stop_type, p_id))

                scalar_updates = {}
                if body.title is not None:
                    scalar_updates["title"] = body.title.strip()
                if body.description is not None:
                    scalar_updates["description"] = body.description
                if body.visibility is not None:
                    scalar_updates["visibility"] = body.visibility
                if body.status is not None:
                    scalar_updates["status"] = body.status
                if body.transport_mode is not None:
                    scalar_updates["transport_mode"] = body.transport_mode
                if body.other_costs_inr is not None:
                    scalar_updates["other_costs_inr"] = body.other_costs_inr
                if body.fare_estimate_source is not None:
                    scalar_updates["fare_estimate_source"] = body.fare_estimate_source

                if body.legs is not None:
                    legs_data = [leg.model_dump() for leg in body.legs]
                    if body.place_ids is not None:
                        expected_ids = place_ids
                    else:
                        expected_ids = [row["place_id"] for row in conn.execute(
                            "SELECT place_id::text AS place_id FROM public.trip_stops WHERE trip_id=%s ORDER BY stop_order", (trip_id,)
                        ).fetchall()]
                    if len(legs_data) != len(expected_ids) - 1:
                        raise HTTPException(status_code=422, detail="Add exactly one transport step for each adjacent pair of route stops.")
                    if any(leg.get("from_place_id") != expected_ids[index] or leg.get("to_place_id") != expected_ids[index + 1] for index, leg in enumerate(legs_data)):
                        raise HTTPException(status_code=422, detail="Each transport step must follow the selected stop order.")
                    scalar_updates["legs"] = json.dumps(legs_data)
                    legs_cost = sum(float(l.get("cost_inr") or 0) for l in legs_data)
                    scalar_updates["estimated_transport_cost_inr"] = legs_cost
                    if body.actual_transport_cost_inr is None and body.status == "completed":
                        scalar_updates["actual_transport_cost_inr"] = legs_cost

                if body.actual_transport_cost_inr is not None:
                    scalar_updates["actual_transport_cost_inr"] = body.actual_transport_cost_inr
                if body.estimated_transport_cost_inr is not None:
                    scalar_updates["estimated_transport_cost_inr"] = body.estimated_transport_cost_inr

                if scalar_updates:
                    set_clauses = []
                    params = []
                    for col, val in scalar_updates.items():
                        if col == "legs":
                            set_clauses.append("legs=%s::jsonb")
                        else:
                            set_clauses.append(f"{col}=%s")
                        params.append(val)
                    params.extend([trip_id, user["id"]])
                    conn.execute(f"UPDATE public.trips SET {','.join(set_clauses)},updated_at=NOW() WHERE id=%s AND owner_id=%s", params)

            row = conn.execute(trip_select_sql("t.id=%s AND t.owner_id=%s"), (user["id"], user["id"], trip_id, user["id"])).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Your trip was not found.")
            conn.commit()
            return _normalize_trip_row(row)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not update the trip: {exc}") from exc


@app.post("/api/trips/{trip_id}/likes", status_code=201)
def like_trip(trip_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            if not can_view_friend_trip(conn, trip_id, user["id"]):
                raise HTTPException(status_code=404, detail="Trip not found.")
            conn.execute("INSERT INTO public.trip_likes(trip_id,user_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (trip_id,user["id"]))
            conn.commit()
        return {"liked": True,"trip_id":trip_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not like trip: {exc}") from exc


@app.delete("/api/trips/{trip_id}/likes")
def unlike_trip(trip_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            if not can_view_friend_trip(conn, trip_id, user["id"]):
                raise HTTPException(status_code=404, detail="Trip not found.")
            conn.execute("DELETE FROM public.trip_likes WHERE trip_id=%s AND user_id=%s", (trip_id,user["id"]))
            conn.commit()
        return {"liked": False,"trip_id":trip_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not unlike trip: {exc}") from exc


@app.put("/api/trips/{trip_id}/reactions")
def react_to_trip(trip_id: int, body: TripReactionRequest, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            if not can_view_friend_trip(conn, trip_id, user["id"]):
                raise HTTPException(status_code=404, detail="Route not found.")
            conn.execute("""
              INSERT INTO public.trip_reactions(trip_id,user_id,reaction) VALUES (%s,%s,%s)
              ON CONFLICT (trip_id,user_id) DO UPDATE SET reaction=EXCLUDED.reaction,created_at=NOW()
            """, (trip_id,user["id"],body.reaction))
            conn.commit()
        return {"reaction": body.reaction,"trip_id": trip_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not react to this route.") from exc


@app.delete("/api/trips/{trip_id}/reactions")
def remove_trip_reaction(trip_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            conn.execute("DELETE FROM public.trip_reactions WHERE trip_id=%s AND user_id=%s", (trip_id,user["id"]))
            conn.commit()
        return {"reaction": None,"trip_id": trip_id}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not remove your reaction.") from exc


@app.post("/api/trips/{trip_id}/photos", status_code=201)
async def upload_trip_photo(trip_id: int, request: Request, x_photo_caption: str = Header(default=""), user: dict = Depends(get_current_user)):
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Photo must be 8 MB or smaller.")
    content_type = request.headers.get("content-type", "").split(";",1)[0].lower()
    image = await request.body()
    if not image or len(image) > 8 * 1024 * 1024:
        raise HTTPException(status_code=413 if len(image) > 8 * 1024 * 1024 else 422, detail="Photo must be non-empty and 8 MB or smaller.")
    if not valid_route_photo(content_type, image):
        raise HTTPException(status_code=415, detail="Upload a valid JPEG, PNG, or WebP photo.")
    caption = unquote(x_photo_caption).strip()[:300] or None
    ext = {"image/jpeg":"jpg","image/png":"png","image/webp":"webp"}[content_type]
    name = f"{uuid.uuid4().hex}.{ext}"
    target = TRIP_PHOTO_ROOT / name
    target.write_bytes(image)
    try:
        with connection() as conn:
            allowed = can_view_friend_trip(conn, trip_id, user["id"])
            owner = conn.execute("SELECT owner_id,visibility,status FROM public.trips WHERE id=%s", (trip_id,)).fetchone()
            if not owner or owner["owner_id"] != user["id"]:
                raise HTTPException(status_code=404, detail="Your route was not found.")
            if owner["visibility"] == "private" or owner["status"] == "wishlisted" or not allowed:
                raise HTTPException(status_code=409, detail="Share the route with followers, friends, or everyone before adding a photo.")
            photo_count = conn.execute("SELECT COUNT(*) AS count FROM public.trip_photos WHERE trip_id=%s", (trip_id,)).fetchone()["count"]
            if photo_count >= 8:
                raise HTTPException(status_code=409, detail="A route can have up to 8 photos.")
            row = conn.execute("""
              INSERT INTO public.trip_photos(trip_id,owner_id,image_path,content_type,byte_size,caption)
              VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,image_path,content_type,byte_size,caption,created_at
            """, (trip_id,user["id"],f"/uploads/trip-photos/{name}",content_type,len(image),caption)).fetchone()
            conn.commit()
            return row
    except HTTPException:
        target.unlink(missing_ok=True)
        raise
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="Could not save the route photo.") from exc


@app.delete("/api/trips/{trip_id}/photos/{photo_id}")
def delete_trip_photo(trip_id: int, photo_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            photo = conn.execute("DELETE FROM public.trip_photos WHERE trip_id=%s AND id=%s AND owner_id=%s RETURNING image_path", (trip_id,photo_id,user["id"])).fetchone()
            if not photo:
                raise HTTPException(status_code=404, detail="Route photo not found.")
            conn.commit()
        (UPLOAD_ROOT / photo["image_path"].removeprefix("/uploads/")).resolve().unlink(missing_ok=True)
        return {"deleted":True,"photo_id":photo_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not remove the route photo.") from exc


@app.get("/api/trips/{trip_id}/photos/{photo_id}/content")
def get_trip_photo_content(trip_id: int, photo_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            if not can_view_friend_trip(conn, trip_id, user["id"]):
                raise HTTPException(status_code=404, detail="Route photo not found.")
            row = conn.execute("SELECT image_path,content_type FROM public.trip_photos WHERE id=%s AND trip_id=%s", (photo_id,trip_id)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Route photo not found.")
        path = (TRIP_PHOTO_ROOT / Path(row["image_path"]).name).resolve()
        if path.parent != TRIP_PHOTO_ROOT.resolve() or not path.is_file():
            raise HTTPException(status_code=404, detail="Route photo file is unavailable.")
        return FileResponse(path, media_type=row["content_type"], headers={"Cache-Control":"private, max-age=300"})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not read the route photo.") from exc


@app.post("/api/trips/{trip_id}/save", status_code=201)
def save_trip_route(trip_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            if not can_view_friend_trip(conn, trip_id, user["id"]):
                raise HTTPException(status_code=404, detail="Trip not found.")
            source = conn.execute("SELECT title,description,transport_mode,estimated_transport_cost_inr,actual_transport_cost_inr,other_costs_inr,fare_estimate_source,route_geometry,route_distance_meters,route_duration_seconds,COALESCE(legs, '[]'::jsonb) AS legs FROM public.trips WHERE id=%s", (trip_id,)).fetchone()
            stops = conn.execute("SELECT place_id::text AS place_id,stop_type,notes FROM public.trip_stops WHERE trip_id=%s ORDER BY stop_order", (trip_id,)).fetchall()
            if len(stops) < 2:
                raise HTTPException(status_code=422, detail="This route has no complete place sequence to save.")
            with conn.transaction():
                clone = conn.execute("""
                  INSERT INTO public.trips(owner_id,title,description,visibility,status,start_place_id,end_place_id,transport_mode,estimated_transport_cost_inr,actual_transport_cost_inr,other_costs_inr,fare_estimate_source,route_geometry,route_distance_meters,route_duration_seconds,legs)
                  SELECT %s,%s,%s,'private','planned',start_place.id,end_place.id,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb
                  FROM public.places start_place,public.places end_place
                  WHERE start_place.id::text=%s AND end_place.id::text=%s RETURNING id
                """, (user["id"],f"Saved: {source['title']}"[:140],source["description"],source["transport_mode"],source["estimated_transport_cost_inr"],source["actual_transport_cost_inr"],source["other_costs_inr"],source["fare_estimate_source"],json.dumps(source["route_geometry"]) if source["route_geometry"] else None,source["route_distance_meters"],source["route_duration_seconds"],json.dumps(source["legs"]),stops[0]["place_id"],stops[-1]["place_id"])).fetchone()
                for index, stop in enumerate(stops):
                    conn.execute("INSERT INTO public.trip_stops(trip_id,place_id,stop_order,stop_type,notes) SELECT %s,id,%s,%s,%s FROM public.places WHERE id::text=%s", (clone["id"],index,stop["stop_type"],stop["notes"],stop["place_id"]))
            return {"id":clone["id"],"title":f"Saved: {source['title']}"[:140],"visibility":"private"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not save route: {exc}") from exc


@app.delete("/api/trips/{trip_id}")
def delete_trip(trip_id: int, user: dict = Depends(get_current_user)):
    try:
        with connection() as conn:
            deleted = conn.execute("DELETE FROM public.trips WHERE id=%s AND owner_id=%s RETURNING id", (trip_id,user["id"])).fetchone()
            if not deleted:
                raise HTTPException(status_code=404, detail="Your trip was not found.")
            conn.commit()
        return {"deleted":True,"trip_id":trip_id}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not delete trip: {exc}") from exc


def ordered_itinerary_ids(request: RouteRequest) -> list[str]:
    origin_id = request.origin_id or "current-location"
    ids = [origin_id, *request.stop_ids, request.destination_id]
    if len(ids) != len(set(ids)):
        raise HTTPException(status_code=422, detail="A place can only appear once in an itinerary.")
    return ids


async def build_itinerary(request: RouteRequest, include_nearby: bool):
    if not request.origin_id and not request.origin_coords:
        raise HTTPException(status_code=422, detail="Choose a starting place or provide starting coordinates.")
    if not request.destination_id:
        raise HTTPException(status_code=422, detail="Choose a destination.")

    origin_place = None
    place_ids_to_fetch = [*request.stop_ids, request.destination_id]
    if request.origin_coords:
        origin_place = {
            "id": "current-location",
            "name": request.origin_coords.name or "Current Location",
            "latitude": float(request.origin_coords.latitude),
            "longitude": float(request.origin_coords.longitude),
            "category": "location",
            "tags": ["current_location"],
        }
    else:
        place_ids_to_fetch.insert(0, request.origin_id)

    if len(place_ids_to_fetch) != len(set(place_ids_to_fetch)):
        raise HTTPException(status_code=422, detail="A place can only appear once in an itinerary.")

    by_id = get_places_by_ids(place_ids_to_fetch)
    ordered = [origin_place] if origin_place else []
    for pid in place_ids_to_fetch:
        ordered.append(by_id[pid])

    # Defensive coordinate check
    for p in ordered:
        try:
            lat = float(p.get("latitude"))
            lon = float(p.get("longitude"))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("Out of range coordinates")
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"Place '{p.get('name', 'Unknown')}' is missing valid coordinates.")

    points = [(float(p["longitude"]), float(p["latitude"])) for p in ordered]
    route = await get_route(points)
    nearby = []
    if include_nearby:
        excluded = set(place_ids_to_fetch)
        for candidate in search_places(limit=settings.places_limit):
            if candidate["id"] in excluded:
                continue
            try:
                clat = float(candidate.get("latitude"))
                clon = float(candidate.get("longitude"))
            except (TypeError, ValueError):
                continue
            distance = distance_to_route((clon, clat), route["geometry"]["coordinates"])
            if distance <= settings.poi_radius_meters:
                nearby.append({**candidate, "distance_from_route_meters": round(distance)})
        nearby.sort(key=lambda item: item["distance_from_route_meters"])
    try:
        bus_estimate = await asyncio.wait_for(
            run_in_threadpool(pmpml_route_estimate, ordered), timeout=8.0
        )
    except asyncio.TimeoutError:
        # The published GTFS timetable and fare search can be expensive on its
        # first request after startup. Return the confirmed road route and POIs
        # promptly rather than leaving the planner spinner blocked.
        bus_estimate = {
            "available": False,
            "currency": "INR",
            "source": "PMPML GTFS schedule and fare chart",
            "reason": "PMPML fare search is still warming up. Using distance-stage estimate.",
            "legs": [],
        }

    total_km = max(0.1, float(route["distance_meters"]) / 1000.0)
    fallback_bus_fare = pune_bus_stage_fare(total_km)
    if not bus_estimate.get("available"):
        bus_estimate = {
            **bus_estimate,
            "fallback_fare_inr": fallback_bus_fare,
            "fare_inr": bus_estimate.get("fare_inr") if bus_estimate.get("fare_inr") is not None else fallback_bus_fare,
            "schedule_type": "distance_stage_estimate",
        }
    else:
        bus_estimate = {**bus_estimate, "schedule_type": "scheduled_gtfs", "fallback_fare_inr": fallback_bus_fare}

    suggested_plans = build_suggested_transit_plans(ordered, route, bus_estimate)

    return {
        "stops": ordered,
        "route": route,
        "transport_estimates": {
            "pmpml_bus": bus_estimate,
            "metered_auto": metered_auto_estimate(total_km),
            "metered_taxi": metered_taxi_estimate(total_km),
            "suggested_plans": suggested_plans,
        },
        "nearby_places": nearby,
        "radius_meters": settings.poi_radius_meters,
    }


@app.post("/api/routes/find")
async def find_matching_routes(request: RouteFindRequest, user: dict = Depends(get_current_user)):
    """Find and rank posted community routes matching a Start -> End pair, plus detailed transit suggestions."""
    if not request.origin_id and not request.origin_coords:
        raise HTTPException(status_code=422, detail="Choose a starting place or provide starting coordinates.")
    if not request.destination_id and not request.destination_coords:
        raise HTTPException(status_code=422, detail="Choose a destination place or provide destination coordinates.")

    place_ids_to_fetch = []
    if request.origin_id:
        place_ids_to_fetch.append(request.origin_id)
    if request.destination_id:
        place_ids_to_fetch.append(request.destination_id)
    by_id = get_places_by_ids(place_ids_to_fetch) if place_ids_to_fetch else {}

    origin_place = (
        {
            "id": "current-location",
            "name": request.origin_coords.name or "Starting Point",
            "latitude": float(request.origin_coords.latitude),
            "longitude": float(request.origin_coords.longitude),
            "category": "location",
        }
        if request.origin_coords
        else by_id[request.origin_id]
    )
    destination_place = (
        {
            "id": "custom-destination",
            "name": request.destination_coords.name or "Destination",
            "latitude": float(request.destination_coords.latitude),
            "longitude": float(request.destination_coords.longitude),
            "category": "location",
        }
        if request.destination_coords
        else by_id[request.destination_id]
    )

    o_pt = (float(origin_place["longitude"]), float(origin_place["latitude"]))
    d_pt = (float(destination_place["longitude"]), float(destination_place["latitude"]))

    # Compute direct OSRM route (graceful haversine fallback if routing provider is temporarily down)
    try:
        direct_route = await get_route([o_pt, d_pt])
    except HTTPException:
        straight_m = max(300.0, haversine(o_pt, d_pt) * 1.25)
        direct_route = {
            "geometry": {"type": "LineString", "coordinates": [[o_pt[0], o_pt[1]], [d_pt[0], d_pt[1]]]},
            "distance_meters": round(straight_m, 1),
            "duration_seconds": round(straight_m / 6.1, 1),
            "legs": [{"distance_meters": round(straight_m, 1), "duration_seconds": round(straight_m / 6.1, 1)}],
            "provider": "Distance fallback",
        }

    ordered = [origin_place, destination_place]
    try:
        bus_estimate = await asyncio.wait_for(run_in_threadpool(pmpml_route_estimate, ordered), timeout=6.0)
    except asyncio.TimeoutError:
        bus_estimate = {"available": False, "currency": "INR", "source": "PMPML stage chart", "legs": []}
    total_km = max(0.1, float(direct_route["distance_meters"]) / 1000.0)
    fallback_bus_fare = pune_bus_stage_fare(total_km)
    if not bus_estimate.get("available"):
        bus_estimate = {**bus_estimate, "fallback_fare_inr": fallback_bus_fare, "fare_inr": fallback_bus_fare, "schedule_type": "distance_stage_estimate"}
    else:
        bus_estimate = {**bus_estimate, "schedule_type": "scheduled_gtfs", "fallback_fare_inr": fallback_bus_fare}

    suggested_plans = build_suggested_transit_plans(ordered, direct_route, bus_estimate)

    # Fetch visible posted routes and rank by Start -> End fit
    where = """
      (t.status IN ('planned','completed') AND (
        t.visibility='public' OR t.owner_id=%s OR
        (t.visibility='followers' AND EXISTS(SELECT 1 FROM public.user_follows uf WHERE uf.follower_id=%s AND uf.following_id=t.owner_id)) OR
        (t.visibility='friends' AND EXISTS(SELECT 1 FROM public.friendships f WHERE f.status='accepted' AND ((f.requester_id=%s AND f.recipient_id=t.owner_id) OR (f.recipient_id=%s AND f.requester_id=t.owner_id))))
      ))
    """
    try:
        with connection() as conn:
            rows = _normalize_trip_rows(conn.execute(trip_select_sql(where), (user["id"], user["id"], user["id"], user["id"], user["id"], user["id"])).fetchall())
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not search posted routes: {exc}") from exc

    matched_routes = []
    max_gap = float(request.max_distance_m)
    for trip in rows:
        stops = trip.get("stops") or []
        if len(stops) < 2:
            continue
        # Evaluate best ordered stop pair (i < j) matching Origin -> Destination
        best_i, best_j = 0, len(stops) - 1
        best_pair_gap = float("inf")
        start_gap_m, end_gap_m = float("inf"), float("inf")
        for i in range(len(stops) - 1):
            si = stops[i]
            if si.get("latitude") is None or si.get("longitude") is None:
                continue
            gap_o = 0.0 if (origin_place.get("id") == si.get("id")) else haversine(o_pt, (float(si["longitude"]), float(si["latitude"])))
            for j in range(i + 1, len(stops)):
                sj = stops[j]
                if sj.get("latitude") is None or sj.get("longitude") is None:
                    continue
                gap_d = 0.0 if (destination_place.get("id") == sj.get("id")) else haversine(d_pt, (float(sj["longitude"]), float(sj["latitude"])))
                pair_gap = gap_o + gap_d
                if pair_gap < best_pair_gap:
                    best_pair_gap = pair_gap
                    best_i, best_j = i, j
                    start_gap_m, end_gap_m = gap_o, gap_d

        if best_pair_gap == float("inf"):
            continue

        # Also check proximity to the route line itself
        coords = (trip.get("route_geometry") or {}).get("coordinates") or []
        line_gap_o = distance_to_route(o_pt, coords) if len(coords) >= 2 else start_gap_m
        line_gap_d = distance_to_route(d_pt, coords) if len(coords) >= 2 else end_gap_m
        effective_start_gap = min(start_gap_m, line_gap_o)
        effective_end_gap = min(end_gap_m, line_gap_d)

        if max(effective_start_gap, effective_end_gap) > max_gap:
            continue

        if start_gap_m <= 450 and end_gap_m <= 450:
            fit_score = 98 if best_i == 0 and best_j == len(stops) - 1 else 93
            fit_label = "Exact Start & End Match" if best_i == 0 and best_j == len(stops) - 1 else "Covers Both Exact Stops"
        elif max(start_gap_m, end_gap_m) <= 1500:
            fit_score = max(75, round(92 - (start_gap_m + end_gap_m) / 200))
            fit_label = "Strong Match · Within 1.5 km"
        else:
            fit_score = max(45, round(74 - (effective_start_gap + effective_end_gap) / 250))
            fit_label = "Nearby Corridor Route"

        reactions_total = sum(int(v or 0) for v in (trip.get("reactions") or {}).values()) + int(trip.get("like_count") or 0)
        matched_routes.append({
            **trip,
            "fit_score": fit_score,
            "fit_label": fit_label,
            "start_gap_meters": round(effective_start_gap),
            "end_gap_meters": round(effective_end_gap),
            "popularity": reactions_total,
        })

    matched_routes.sort(
        key=lambda item: (
            -item["fit_score"],
            item["start_gap_meters"] + item["end_gap_meters"],
            float(item.get("total_cost_inr") or 0),
            -item["popularity"],
        )
    )

    return {
        "origin": origin_place,
        "destination": destination_place,
        "direct_route": direct_route,
        "transport_estimates": {
            "pmpml_bus": bus_estimate,
            "metered_auto": metered_auto_estimate(total_km),
            "metered_taxi": metered_taxi_estimate(total_km),
        },
        "matched_routes": matched_routes,
        "suggested_plans": suggested_plans,
    }


@app.post("/api/routes/preview")
async def route_preview(request: RouteRequest):
    return await build_itinerary(request.model_copy(update={"stop_ids": []}), True)


@app.post("/api/routes/itinerary")
async def itinerary(request: RouteRequest):
    return await build_itinerary(request, True)


