from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field


class Place(BaseModel):
    id: str
    name: str
    name_local: str | None = None
    category: str | None = None
    latitude: float
    longitude: float
    address: str | None = None
    opening_hours: str | None = None
    website: str | None = None
    phone: str | None = None
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    image: dict[str, Any] | None = None


class Coordinates(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    name: str = "Current Location"


class RouteRequest(BaseModel):
    origin_id: str | None = None
    origin_coords: Coordinates | None = None
    destination_id: str
    stop_ids: list[str] = Field(default_factory=list, max_length=20)


class RouteFindRequest(BaseModel):
    origin_id: str | None = None
    origin_coords: Coordinates | None = None
    destination_id: str | None = None
    destination_coords: Coordinates | None = None
    max_distance_m: int = Field(default=3500, ge=200, le=20000)


class FirebaseProfileRequest(BaseModel):
    # Identity, email and verification status are read only from the
    # Firebase-verified ID token, never from client-supplied claims.
    display_name: str | None = Field(default=None, min_length=2, max_length=80)


class PreferencesRequest(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=20)
    travel_style: Literal['solo', 'friends', 'family', 'couple'] | None = None
    preferred_pace: Literal['relaxed', 'packed'] | None = None
    budget_preference: Literal['low', 'moderate', 'high'] | None = None


class ProfileRequest(BaseModel):
    display_name: str = Field(min_length=2, max_length=80)
    profile_image_url: str | None = Field(default=None, max_length=1000)


class FriendRequest(BaseModel):
    user_id: int


class FriendResponseRequest(BaseModel):
    status: Literal['accepted', 'rejected']


class TripLeg(BaseModel):
    from_name: str = Field(min_length=1, max_length=160)
    to_name: str = Field(min_length=1, max_length=160)
    from_place_id: str | None = None
    to_place_id: str | None = None
    mode: str = Field(default="auto", max_length=40)
    cost_inr: float = Field(default=0, ge=0, le=1000000)
    notes: str | None = Field(default=None, max_length=500)
    route_number: str | None = Field(default=None, max_length=60)
    distance_km: float | None = Field(default=None, ge=0, le=1000)
    duration_minutes: int | None = Field(default=None, ge=0, le=10000)
    instruction: str | None = Field(default=None, max_length=500)


class TripCreateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=140)
    description: str | None = Field(default=None, max_length=4000)
    visibility: Literal['private', 'friends', 'followers', 'public'] = 'private'
    status: Literal['planned', 'wishlisted', 'completed'] = 'planned'
    place_ids: list[str] = Field(min_length=2, max_length=50)
    transport_mode: Literal['pmpml_bus', 'metered_auto', 'metered_taxi', 'custom_estimate', 'multi_modal'] | None = None
    estimated_transport_cost_inr: float | None = Field(default=None, ge=0, le=1000000)
    actual_transport_cost_inr: float | None = Field(default=None, ge=0, le=1000000)
    other_costs_inr: float = Field(default=0, ge=0, le=1000000)
    fare_estimate_source: str | None = Field(default=None, max_length=160)
    legs: list[TripLeg] = Field(default_factory=list)


class TripUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=140)
    description: str | None = Field(default=None, max_length=4000)
    visibility: Literal['private', 'friends', 'followers', 'public'] | None = None
    status: Literal['planned', 'wishlisted', 'completed'] | None = None
    place_ids: list[str] | None = Field(default=None, min_length=2, max_length=50)
    transport_mode: Literal['pmpml_bus', 'metered_auto', 'metered_taxi', 'custom_estimate', 'multi_modal'] | None = None
    estimated_transport_cost_inr: float | None = Field(default=None, ge=0, le=1000000)
    actual_transport_cost_inr: float | None = Field(default=None, ge=0, le=1000000)
    other_costs_inr: float | None = Field(default=None, ge=0, le=1000000)
    fare_estimate_source: str | None = Field(default=None, max_length=160)
    legs: list[TripLeg] | None = None


class TripReactionRequest(BaseModel):
    reaction: Literal['heart', 'fire', 'clap']


class PlaceVisitRequest(BaseModel):
    visit_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

