"""Offline PMPML journey and fare estimates from a local GTFS feed.

The feed is community-generated (croyla/pmpml-gtfs), not an official GTFS
release. It contains routes, stop locations, trips, schedules and shapes; fares
are calculated from the published 11-stage PMPML schedule because the feed has
no fare_attributes.txt or fare_rules.txt.
"""

from __future__ import annotations

import csv
import io
import math
import zipfile
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

FEED_PATH = Path(__file__).resolve().parents[2] / "data" / "raw" / "pmpml_gtfs_compat.zip"
FEED_SOURCE = "PMPML community GTFS (croyla/pmpml-gtfs) + PMPML 11-stage fare chart"
FEED_SOURCE_URL = "https://github.com/croyla/pmpml-gtfs"
FARE_SOURCE_URL = "https://indianexpress.com/article/cities/pune/public-transport-pune-buses-more-expensive-than-metro-10193408/"
FEED_INFO_URL = "https://blrtransit.com"
PUNE_TZ = ZoneInfo("Asia/Kolkata")
WALK_RADIUS_M = 1200
WALK_SPEED_MPS = 1.2
TRANSFER_BUFFER_SECONDS = 300

# Published single-ticket stages: first 30 km are 5 km stages, then 10 km
# stages through 80 km. The published chart's last (70–80 km) stage is ₹120.
FARE_BANDS_KM_INR = (
    (5, 10), (10, 20), (15, 30), (20, 40), (25, 50), (30, 60),
    (40, 70), (50, 80), (60, 90), (70, 100), (80, 120),
)


def _csv_rows(archive: zipfile.ZipFile, filename: str) -> Iterator[dict[str, str]]:
    try:
        handle = archive.open(filename)
    except KeyError:
        return
    with handle, io.TextIOWrapper(handle, encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


@lru_cache(maxsize=1)
def _load_feed() -> dict[str, Any] | None:
    if not FEED_PATH.is_file():
        return None
    try:
        with zipfile.ZipFile(FEED_PATH) as archive:
            info_rows = list(_csv_rows(archive, "feed_info.txt"))
            stops: dict[str, dict[str, Any]] = {}
            for row in _csv_rows(archive, "stops.txt"):
                try:
                    stops[row["stop_id"]] = {
                        "id": row["stop_id"], "name": row["stop_name"],
                        "lat": float(row["stop_lat"]), "lon": float(row["stop_lon"]),
                    }
                except (KeyError, TypeError, ValueError):
                    continue

            routes = {row["route_id"]: row for row in _csv_rows(archive, "routes.txt") if row.get("route_id")}
            trips = {row["trip_id"]: row for row in _csv_rows(archive, "trips.txt") if row.get("trip_id")}
            stop_times: dict[str, list[dict[str, Any]]] = {}
            for row in _csv_rows(archive, "stop_times.txt"):
                try:
                    if row["trip_id"] not in trips or row["stop_id"] not in stops:
                        continue
                    stop_times.setdefault(row["trip_id"], []).append({
                        "stop_id": row["stop_id"],
                        "arrival": _parse_gtfs_time(row["arrival_time"]),
                        "departure": _parse_gtfs_time(row["departure_time"]),
                        "sequence": int(row["stop_sequence"]),
                    })
                except (KeyError, TypeError, ValueError):
                    continue
            for values in stop_times.values():
                values.sort(key=lambda item: item["sequence"])

            shapes: dict[str, list[tuple[int, float, float]]] = {}
            for row in _csv_rows(archive, "shapes.txt"):
                try:
                    shapes.setdefault(row["shape_id"], []).append((int(row["shape_pt_sequence"]), float(row["shape_pt_lat"]), float(row["shape_pt_lon"])))
                except (KeyError, TypeError, ValueError):
                    continue
            shapes = {key: [(lat, lon) for _, lat, lon in sorted(points)] for key, points in shapes.items()}

            calendars = {row["service_id"]: row for row in _csv_rows(archive, "calendar.txt") if row.get("service_id")}
            exceptions: dict[tuple[str, str], int] = {}
            for row in _csv_rows(archive, "calendar_dates.txt"):
                if row.get("service_id") and row.get("date") and row.get("exception_type"):
                    try:
                        exceptions[(row["date"], row["service_id"])] = int(row["exception_type"])
                    except ValueError:
                        pass
    except (OSError, zipfile.BadZipFile):
        return None

    feed_info = info_rows[0] if info_rows else {}
    return {
        "stops": stops, "routes": routes, "trips": trips, "stop_times": stop_times,
        "shapes": shapes, "calendars": calendars, "exceptions": exceptions,
        "feed_info": feed_info, "shape_distance_cache": {},
    }


def _parse_gtfs_time(value: str) -> int:
    hours, minutes, seconds = (int(part) for part in value.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _date_key(value: date) -> str:
    return value.strftime("%Y%m%d")


def _active_services(feed: dict[str, Any], service_date: date) -> set[str]:
    key = _date_key(service_date)
    weekday = service_date.strftime("%A").lower()
    active = set()
    for service_id, row in feed["calendars"].items():
        if row.get(weekday) == "1" and row.get("start_date", "99999999") <= key <= row.get("end_date", "00000000"):
            active.add(service_id)
    for (exception_date, service_id), exception_type in feed["exceptions"].items():
        if exception_date == key:
            if exception_type == 1:
                active.add(service_id)
            elif exception_type == 2:
                active.discard(service_id)
    return active


def _haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(min(1.0, h)))


def _shape_segment_distances(feed: dict[str, Any], trip: dict[str, str], pattern: list[dict[str, Any]]) -> list[float]:
    shape_id = trip.get("shape_id")
    points = feed["shapes"].get(shape_id or "")
    stop_ids = tuple(item["stop_id"] for item in pattern)
    cache_key = (shape_id, stop_ids)
    cached = feed["shape_distance_cache"].get(cache_key)
    if cached is not None:
        return cached

    distances: list[float] = []
    if points and len(points) > 1:
        cumulative = [0.0]
        for a, b in zip(points, points[1:]):
            cumulative.append(cumulative[-1] + _haversine_m(a, b))
        matched_indices: list[int] = []
        next_index = 0
        for item in pattern:
            stop = feed["stops"][item["stop_id"]]
            best_index = next_index
            best_distance = float("inf")
            lat_scale = 111_000.0
            lon_scale = 111_000.0 * math.cos(math.radians(stop["lat"]))
            for idx in range(next_index, len(points)):
                point_lat, point_lon = points[idx]
                distance = ((stop["lat"] - point_lat) * lat_scale) ** 2 + ((stop["lon"] - point_lon) * lon_scale) ** 2
                if distance < best_distance:
                    best_index, best_distance = idx, distance
                # Once the shape has moved well past the stop, later points
                # generally cannot be a closer match; do not truncate loops.
            matched_indices.append(best_index)
            next_index = best_index
        distances = [max(0.0, cumulative[b] - cumulative[a]) for a, b in zip(matched_indices, matched_indices[1:])]

    if len(distances) != max(0, len(pattern) - 1) or not any(distances):
        distances = [
            _haversine_m(
                (feed["stops"][a["stop_id"]]["lat"], feed["stops"][a["stop_id"]]["lon"]),
                (feed["stops"][b["stop_id"]]["lat"], feed["stops"][b["stop_id"]]["lon"]),
            )
            for a, b in zip(pattern, pattern[1:])
        ]
    feed["shape_distance_cache"][cache_key] = distances
    return distances


def _fare_for_distance(distance_km: float) -> int | None:
    if distance_km <= 0 or distance_km > 80:
        return None
    for limit, fare in FARE_BANDS_KM_INR:
        if distance_km <= limit:
            return fare
    return None


@dataclass(frozen=True)
class _Connection:
    trip_id: str
    route_id: str
    from_stop: str
    to_stop: str
    departure: int
    arrival: int
    distance_km: float


@dataclass(frozen=True)
class _State:
    stop_id: str
    arrival: int
    trip_id: str | None
    previous: "_State | None"
    connection: _Connection | None


@lru_cache(maxsize=10)
def _connections_for_date(date_value: date) -> tuple[tuple[_Connection, ...], tuple[int, ...]]:
    feed = _load_feed()
    if not feed:
        return (), ()
    active = _active_services(feed, date_value)
    items = []
    for trip_id, trip in feed["trips"].items():
        if trip.get("service_id") not in active:
            continue
        pattern = feed["stop_times"].get(trip_id, [])
        if len(pattern) < 2:
            continue
        dists = _shape_segment_distances(feed, trip, pattern)
        route_id = trip.get("route_id", "")
        for idx, (left, right) in enumerate(zip(pattern, pattern[1:])):
            if right["arrival"] < left["departure"]:
                continue
            items.append(_Connection(
                trip_id=trip_id, route_id=route_id,
                from_stop=left["stop_id"], to_stop=right["stop_id"],
                departure=left["departure"], arrival=right["arrival"],
                distance_km=dists[idx] / 1000,
            ))
    items.sort(key=lambda item: item.departure)
    return tuple(items), tuple(item.departure for item in items)


def _candidate_stops(feed: dict[str, Any], coords: tuple[float, float]) -> list[tuple[str, float]]:
    lat, lon = coords
    candidates = []
    for stop_id, stop in feed["stops"].items():
        # Quick bounding box before great-circle distance.
        if abs(stop["lat"] - lat) > 0.014 or abs(stop["lon"] - lon) > 0.018:
            continue
        distance = _haversine_m(coords, (stop["lat"], stop["lon"]))
        if distance <= WALK_RADIUS_M:
            candidates.append((stop_id, distance))
    candidates.sort(key=lambda item: item[1])
    return candidates


def _format_time(seconds: int) -> str:
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    return f"{hours % 24:02d}:{minutes:02d}" + (" (+1 day)" if hours >= 24 else "")


def _journey_for_leg(
    feed: dict[str, Any], connections: tuple[_Connection, ...], departures: tuple[int, ...],
    origin: dict[str, Any], destination: dict[str, Any], departure_after: int,
) -> dict[str, Any] | None:
    start_coords = (float(origin["latitude"]), float(origin["longitude"]))
    end_coords = (float(destination["latitude"]), float(destination["longitude"]))
    starts = _candidate_stops(feed, start_coords)
    ends = dict(_candidate_stops(feed, end_coords))
    if not starts or not ends:
        return None
    best: dict[str, dict[str | None, _State]] = {}
    best_final_arrival: int | None = None
    for stop_id, distance in starts:
        state = _State(stop_id, departure_after + math.ceil(distance / WALK_SPEED_MPS), None, None, None)
        options = best.setdefault(stop_id, {})
        if None not in options or state.arrival < options[None].arrival:
            options[None] = state

    first = bisect_left(departures, departure_after)
    for connection in connections[first:]:
        # A later departure cannot beat an already known arrival because a
        # scheduled connection cannot arrive before it departs.
        if best_final_arrival is not None and connection.departure >= best_final_arrival:
            break
        options = best.get(connection.from_stop)
        if not options:
            continue
        same_trip = options.get(connection.trip_id)
        other_trip = min((state for trip_id, state in options.items() if trip_id != connection.trip_id), key=lambda item: item.arrival, default=None)
        usable = []
        if same_trip and same_trip.arrival <= connection.departure:
            usable.append(same_trip)
        if other_trip:
            buffer = 0 if other_trip.trip_id is None else TRANSFER_BUFFER_SECONDS
            if other_trip.arrival + buffer <= connection.departure:
                usable.append(other_trip)
        if not usable:
            continue
        state = min(usable, key=lambda item: item.arrival)
        candidate = _State(connection.to_stop, connection.arrival, connection.trip_id, state, connection)
        target_options = best.setdefault(connection.to_stop, {})
        if connection.trip_id not in target_options or candidate.arrival < target_options[connection.trip_id].arrival:
            target_options[connection.trip_id] = candidate
            if connection.to_stop in ends:
                walk_seconds = math.ceil(ends[connection.to_stop] / WALK_SPEED_MPS)
                final_arrival = candidate.arrival + walk_seconds
                if best_final_arrival is None or final_arrival < best_final_arrival:
                    best_final_arrival = final_arrival

    winner: tuple[int, str, _State, float] | None = None
    for stop_id, walk_distance in ends.items():
        states = best.get(stop_id, {}).values()
        state = min(states, key=lambda item: item.arrival, default=None)
        if state is None:
            continue
        final_arrival = state.arrival + math.ceil(walk_distance / WALK_SPEED_MPS)
        if winner is None or final_arrival < winner[0]:
            winner = (final_arrival, stop_id, state, walk_distance)
    if not winner:
        return None

    final_arrival, alight_stop_id, final_state, end_walk_m = winner
    used_connections: list[_Connection] = []
    node = final_state
    while node and node.connection:
        used_connections.append(node.connection)
        node = node.previous
    used_connections.reverse()
    rides: list[dict[str, Any]] = []
    for conn in used_connections:
        if not rides or rides[-1]["trip_id"] != conn.trip_id:
            route = feed["routes"].get(conn.route_id, {})
            trip = feed["trips"].get(conn.trip_id, {})
            from_stop = feed["stops"][conn.from_stop]
            rides.append({
                "trip_id": conn.trip_id,
                "route": route.get("route_short_name") or conn.route_id,
                "route_name": route.get("route_long_name") or "PMPML bus",
                "headsign": trip.get("trip_headsign") or "",
                "board_stop": from_stop["name"],
                "alight_stop": feed["stops"][conn.to_stop]["name"],
                "departure_time": _format_time(conn.departure),
                "arrival_time": _format_time(conn.arrival),
                "distance_km": 0.0,
            })
        rides[-1]["alight_stop"] = feed["stops"][conn.to_stop]["name"]
        rides[-1]["arrival_time"] = _format_time(conn.arrival)
        rides[-1]["distance_km"] += conn.distance_km

    ride_fare = 0
    for ride in rides:
        ride["distance_km"] = round(ride["distance_km"], 2)
        ride["fare_inr"] = _fare_for_distance(ride["distance_km"])
        if ride["fare_inr"] is None:
            return None
        ride_fare += ride["fare_inr"]
        ride.pop("trip_id", None)

    return {
        "origin": origin.get("name") or "Starting point",
        "destination": destination.get("name") or "Destination",
        "departure_time": rides[0]["departure_time"] if rides else _format_time(departure_after),
        "arrival_time": _format_time(final_arrival),
        "walk_to_bus_stop_m": round(dict(starts).get(used_connections[0].from_stop, 0)) if used_connections else 0,
        "walk_from_bus_stop_m": round(end_walk_m),
        "transfers": max(0, len(rides) - 1),
        "fare_inr": ride_fare,
        "rides": rides,
    }


def _unavailable(reason: str, feed: dict[str, Any] | None = None, legs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    info = (feed or {}).get("feed_info", {})
    return {
        "available": False,
        "currency": "INR",
        "source": FEED_SOURCE,
        "source_url": FEED_SOURCE_URL,
        "fare_source": "PMPML 11-stage fare chart (2025)",
        "fare_source_url": FARE_SOURCE_URL,
        "feed_start_date": info.get("feed_start_date"),
        "feed_end_date": info.get("feed_end_date"),
        "reason": reason,
        "legs": legs or [],
    }


def pmpml_route_estimate(stops: list[dict[str, Any]]) -> dict[str, Any]:
    """Find scheduled bus connection(s) and apply the PMPML stage fare per ride."""
    feed = _load_feed()
    if not feed:
        return _unavailable("PMPML GTFS data is missing or unreadable.")
    now = datetime.now(PUNE_TZ)
    info = feed["feed_info"]
    feed_start = info.get("feed_start_date")
    feed_end = info.get("feed_end_date")
    today_key = _date_key(now.date())
    if (feed_start and today_key < feed_start) or (feed_end and today_key > feed_end):
        return _unavailable("The local GTFS feed is outside its published validity dates. Update the feed before using its timetable.", feed)
    if len(stops) < 2:
        return _unavailable("Choose a start and destination first.", feed)
    services = _active_services(feed, now.date())
    if not services:
        return _unavailable("The GTFS feed has no service scheduled for today.", feed)
    connections, departures = _connections_for_date(now.date())
    if not connections:
        return _unavailable("No active scheduled bus trips were found in the GTFS feed.", feed)

    leg_results = []
    for index, (origin, destination) in enumerate(zip(stops, stops[1:]), start=1):
        journey = _journey_for_leg(feed, connections, departures, origin, destination, now.hour * 3600 + now.minute * 60)
        if journey is None:
            return _unavailable(f"No feasible scheduled PMPML bus journey was found for leg {index} within walking distance of its stops.", feed, leg_results)
        journey["leg"] = index
        leg_results.append(journey)

    return {
        "available": True,
        "currency": "INR",
        "fare_inr": sum(leg["fare_inr"] for leg in leg_results),
        "source": FEED_SOURCE,
        "source_url": FEED_SOURCE_URL,
        "fare_source": "PMPML 11-stage fare chart (2025)",
        "fare_source_url": FARE_SOURCE_URL,
        "feed_publisher": info.get("feed_publisher_name"),
        "feed_start_date": feed_start,
        "feed_end_date": feed_end,
        "legs": leg_results,
    }
