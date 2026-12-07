"""Distance-based Pune metered-fare estimates from the current RTA rates."""

from decimal import Decimal, ROUND_HALF_UP
from math import asin, cos, radians, sin, sqrt

PUNE_AUTO_BASE_INR = Decimal("30")
PUNE_AUTO_INCLUDED_KM = Decimal("1.5")
PUNE_AUTO_RATE_PER_KM_INR = Decimal("20")
PUNE_TAXI_BASE_INR = Decimal("37")
PUNE_TAXI_INCLUDED_KM = Decimal("1.5")
PUNE_TAXI_RATE_PER_KM_INR = Decimal("25")
NIGHT_SURCHARGE_MULTIPLIER = Decimal("1.25")
PUNE_AUTO_RATE_SOURCE = "Pune RTA fare revision effective 2026-09-01"
PUNE_AUTO_RATE_SOURCE_URL = "https://www.hindustantimes.com/india-news/pune-auto-fares-to-be-hiked-to-30-from-september-1-101785826815143.html"
PUNE_TAXI_RATE_SOURCE = "Pune metered taxi rate reported by Pune RTA (2026)"
PUNE_TAXI_RATE_SOURCE_URL = "https://indianexpress.com/article/cities/pune/with-sept-1-deadline-set-pune-riders-count-on-new-aggregator-rules-to-curb-overcharging-10812248/"

PMPML_STAGE_BANDS_KM_INR = (
    (5.0, 10), (10.0, 20), (15.0, 30), (20.0, 40), (25.0, 50), (30.0, 60),
    (40.0, 70), (50.0, 80), (60.0, 90), (70.0, 100), (80.0, 120),
)

PUNE_METRO_STATIONS = [
    {"name": "Swargate Metro", "line": "Purple Line", "lat": 18.5018, "lon": 73.8636},
    {"name": "Mandai Metro", "line": "Purple Line", "lat": 18.5103, "lon": 73.8569},
    {"name": "Kasba Peth Metro", "line": "Purple Line", "lat": 18.5193, "lon": 73.8583},
    {"name": "Civil Court Interchange", "line": "Purple & Aqua Line", "lat": 18.5262, "lon": 73.8555},
    {"name": "Shivajinagar Metro", "line": "Purple Line", "lat": 18.5314, "lon": 73.8482},
    {"name": "Range Hills Metro", "line": "Purple Line", "lat": 18.5453, "lon": 73.8404},
    {"name": "Deccan Gymkhana Metro", "line": "Aqua Line", "lat": 18.5159, "lon": 73.8415},
    {"name": "Garware College Metro", "line": "Aqua Line", "lat": 18.5112, "lon": 73.8364},
    {"name": "Nal Stop Metro", "line": "Aqua Line", "lat": 18.5076, "lon": 73.8315},
    {"name": "Vanaz Metro", "line": "Aqua Line", "lat": 18.5105, "lon": 73.8091},
    {"name": "PMC Metro", "line": "Aqua Line", "lat": 18.5236, "lon": 73.8529},
    {"name": "Pune Railway Station Metro", "line": "Aqua Line", "lat": 18.5289, "lon": 73.8744},
    {"name": "Ruby Hall Clinic Metro", "line": "Aqua Line", "lat": 18.5326, "lon": 73.8778},
    {"name": "Bund Garden Metro", "line": "Aqua Line", "lat": 18.5389, "lon": 73.8834},
    {"name": "Yerwada Metro", "line": "Aqua Line", "lat": 18.5508, "lon": 73.8902},
    {"name": "Kalyani Nagar Metro", "line": "Aqua Line", "lat": 18.5488, "lon": 73.9032},
    {"name": "Ramwadi Metro", "line": "Aqua Line", "lat": 18.5528, "lon": 73.9136},
]


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    rlat1, rlon1, rlat2, rlon2 = map(radians, (lat1, lon1, lat2, lon2))
    dlat = rlat2 - rlat1
    dlon = rlon2 - rlon1
    h = sin(dlat / 2) ** 2 + cos(rlat1) * cos(rlat2) * sin(dlon / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(min(1.0, h)))


def _nearest_metro_station(lat: float, lon: float) -> tuple[dict, float]:
    best = None
    best_km = float("inf")
    for station in PUNE_METRO_STATIONS:
        d = _haversine_km(lat, lon, station["lat"], station["lon"])
        if d < best_km:
            best_km = d
            best = station
    return best, best_km


def pune_bus_stage_fare(distance_km: float) -> int:
    if distance_km <= 0:
        return 10
    for limit_km, fare in PMPML_STAGE_BANDS_KM_INR:
        if distance_km <= limit_km:
            return fare
    return 120


def pune_metro_fare(distance_km: float) -> int:
    if distance_km <= 2.0:
        return 10
    if distance_km <= 4.0:
        return 15
    if distance_km <= 8.0:
        return 20
    if distance_km <= 12.0:
        return 25
    if distance_km <= 18.0:
        return 30
    return 35


def _metered_fare(distance_km: float, base: Decimal, included_km: Decimal, rate: Decimal) -> int | None:
    if distance_km <= 0:
        return 30 if base == PUNE_AUTO_BASE_INR else 37
    distance = Decimal(str(distance_km))
    amount = base + max(Decimal("0"), distance - included_km) * rate
    return int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def metered_auto_estimate(distance_km: float) -> dict:
    day_fare = _metered_fare(distance_km, PUNE_AUTO_BASE_INR, PUNE_AUTO_INCLUDED_KM, PUNE_AUTO_RATE_PER_KM_INR)
    night_fare = int((Decimal(day_fare) * NIGHT_SURCHARGE_MULTIPLIER).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return {
        "available": True,
        "currency": "INR",
        "day_fare_inr": day_fare,
        "night_fare_inr": night_fare,
        "included_km": float(PUNE_AUTO_INCLUDED_KM),
        "rate_per_km_inr": float(PUNE_AUTO_RATE_PER_KM_INR),
        "night_surcharge_percent": 25,
        "source": PUNE_AUTO_RATE_SOURCE,
        "source_url": PUNE_AUTO_RATE_SOURCE_URL,
        "basis": "OSRM road distance and Pune meter tariff formula; no waiting, traffic, or extra charges included.",
    }


def metered_taxi_estimate(distance_km: float) -> dict:
    fare = _metered_fare(distance_km, PUNE_TAXI_BASE_INR, PUNE_TAXI_INCLUDED_KM, PUNE_TAXI_RATE_PER_KM_INR)
    return {
        "available": True,
        "currency": "INR",
        "fare_inr": fare,
        "included_km": float(PUNE_TAXI_INCLUDED_KM),
        "rate_per_km_inr": float(PUNE_TAXI_RATE_PER_KM_INR),
        "source": PUNE_TAXI_RATE_SOURCE,
        "source_url": PUNE_TAXI_RATE_SOURCE_URL,
        "basis": "OSRM road distance and Pune metered taxi tariff formula; this is not an Uber/Ola upfront quote.",
    }


def build_suggested_transit_plans(stops: list[dict], route: dict, bus_estimate: dict | None = None) -> list[dict]:
    """Generate non-null, step-by-step Pune transit plans (Bus, Metro+Auto, Auto, Taxi) for any stop list."""
    if len(stops) < 2:
        return []
    total_km = max(0.1, float(route.get("distance_meters") or 0) / 1000.0)
    total_min = max(1, round(float(route.get("duration_seconds") or 0) / 60.0))
    raw_legs = route.get("legs") or []

    # 1. PMPML Bus plan (prefer GTFS scheduled rides if available, otherwise stage-distance estimate)
    bus_legs: list[dict] = []
    if bus_estimate and bus_estimate.get("available") and bus_estimate.get("legs"):
        for idx, (origin, dest) in enumerate(zip(stops, stops[1:])):
            gtfs_leg = bus_estimate["legs"][idx] if idx < len(bus_estimate["legs"]) else None
            if gtfs_leg and gtfs_leg.get("rides"):
                rides_text = " -> ".join(
                    f"Bus {r['route']} ({r['board_stop']} to {r['alight_stop']}, {r.get('departure_time', '')}-{r.get('arrival_time', '')}, Rs.{r['fare_inr']})"
                    for r in gtfs_leg["rides"]
                )
                first_ride = gtfs_leg["rides"][0]
                bus_legs.append({
                    "from_place_id": None if origin.get("id") == "current-location" else origin.get("id"),
                    "to_place_id": None if dest.get("id") == "current-location" else dest.get("id"),
                    "from_name": origin["name"],
                    "to_name": dest["name"],
                    "mode": "bus",
                    "route_number": str(first_ride.get("route") or "PMPML"),
                    "cost_inr": int(gtfs_leg.get("fare_inr") or 10),
                    "distance_km": round(sum(float(r.get("distance_km") or 0) for r in gtfs_leg["rides"]), 2),
                    "duration_minutes": max(5, round((raw_legs[idx]["duration_seconds"] if idx < len(raw_legs) else total_min * 60 / max(1, len(stops) - 1)) / 60)),
                    "notes": f"Take PMPML {rides_text}",
                    "instruction": f"Take PMPML {rides_text}",
                })
                continue
            seg_km = (raw_legs[idx]["distance_meters"] / 1000.0) if idx < len(raw_legs) else total_km / max(1, len(stops) - 1)
            seg_min = max(5, round(((raw_legs[idx]["duration_seconds"]) if idx < len(raw_legs) else total_min * 60 / max(1, len(stops) - 1)) / 60))
            fare = pune_bus_stage_fare(seg_km)
            bus_legs.append({
                "from_place_id": None if origin.get("id") == "current-location" else origin.get("id"),
                "to_place_id": None if dest.get("id") == "current-location" else dest.get("id"),
                "from_name": origin["name"],
                "to_name": dest["name"],
                "mode": "bus",
                "route_number": "PMPML",
                "cost_inr": fare,
                "distance_km": round(seg_km, 2),
                "duration_minutes": seg_min,
                "notes": f"Take PMPML bus from {origin['name']} to {dest['name']} ({seg_km:.1f} km, Rs.{fare} fare)",
                "instruction": f"Take PMPML bus from {origin['name']} with ₹{fare} fare to reach {dest['name']} (~{seg_min} min)",
            })
    else:
        for idx, (origin, dest) in enumerate(zip(stops, stops[1:])):
            seg_km = (raw_legs[idx]["distance_meters"] / 1000.0) if idx < len(raw_legs) else _haversine_km(
                float(origin["latitude"]), float(origin["longitude"]),
                float(dest["latitude"]), float(dest["longitude"]),
            )
            seg_min = max(5, round(((raw_legs[idx]["duration_seconds"]) if idx < len(raw_legs) else seg_km * 3.5 * 60) / 60))
            fare = pune_bus_stage_fare(seg_km)
            bus_legs.append({
                "from_place_id": None if origin.get("id") == "current-location" else origin.get("id"),
                "to_place_id": None if dest.get("id") == "current-location" else dest.get("id"),
                "from_name": origin["name"],
                "to_name": dest["name"],
                "mode": "bus",
                "route_number": "PMPML Stage",
                "cost_inr": fare,
                "distance_km": round(seg_km, 2),
                "duration_minutes": seg_min,
                "notes": f"Take PMPML bus from {origin['name']} towards {dest['name']} (~{seg_km:.1f} km, Rs.{fare} stage fare)",
                "instruction": f"Take PMPML bus from {origin['name']} with ₹{fare} fare to reach {dest['name']} (~{seg_min} min)",
            })

    plans = [
        {
            "id": "pmpml_bus",
            "title": "PMPML Bus Corridor",
            "transport_mode": "pmpml_bus",
            "badge": "Scheduled GTFS" if (bus_estimate and bus_estimate.get("available")) else "Stage Estimate",
            "total_cost_inr": sum(leg["cost_inr"] for leg in bus_legs),
            "distance_km": round(total_km, 1),
            "duration_minutes": max(total_min, sum(leg["duration_minutes"] for leg in bus_legs)),
            "summary": " → ".join(leg["instruction"] for leg in bus_legs),
            "legs": bus_legs,
        }
    ]

    # 2. Pune Metro + Auto / Walk Connector Plan (for multi-modal corridor travel)
    origin_stop, dest_stop = stops[0], stops[-1]
    start_station, start_walk_km = _nearest_metro_station(float(origin_stop["latitude"]), float(origin_stop["longitude"]))
    end_station, end_walk_km = _nearest_metro_station(float(dest_stop["latitude"]), float(dest_stop["longitude"]))
    if start_station and end_station and start_station["name"] != end_station["name"]:
        metro_km = _haversine_km(start_station["lat"], start_station["lon"], end_station["lat"], end_station["lon"])
        metro_cost = pune_metro_fare(metro_km)
        first_mode = "walk" if start_walk_km <= 0.7 else "auto"
        first_cost = 0 if first_mode == "walk" else (_metered_fare(start_walk_km, PUNE_AUTO_BASE_INR, PUNE_AUTO_INCLUDED_KM, PUNE_AUTO_RATE_PER_KM_INR) or 25)
        last_mode = "walk" if end_walk_km <= 0.7 else "auto"
        last_cost = 0 if last_mode == "walk" else (_metered_fare(end_walk_km, PUNE_AUTO_BASE_INR, PUNE_AUTO_INCLUDED_KM, PUNE_AUTO_RATE_PER_KM_INR) or 25)

        if len(stops) == 2:
            # Detailed multi-modal leg breakdown for A -> B via Metro
            multimodal_legs = [
                {
                    "from_place_id": None if origin_stop.get("id") == "current-location" else origin_stop.get("id"),
                    "to_place_id": None if dest_stop.get("id") == "current-location" else dest_stop.get("id"),
                    "from_name": origin_stop["name"],
                    "to_name": dest_stop["name"],
                    "mode": "metro",
                    "route_number": f"{start_station['line']}",
                    "cost_inr": first_cost + metro_cost + last_cost,
                    "distance_km": round(start_walk_km + metro_km + end_walk_km, 2),
                    "duration_minutes": max(10, round((start_walk_km * 4 + metro_km * 2.2 + end_walk_km * 4))),
                    "notes": (
                        f"{'Walk' if first_mode == 'walk' else f'Take auto (₹{first_cost})'} from {origin_stop['name']} to {start_station['name']}; "
                        f"take {start_station['line']} Metro to {end_station['name']} (₹{metro_cost}); "
                        f"{'walk' if last_mode == 'walk' else f'take auto (₹{last_cost})'} to {dest_stop['name']}"
                    ),
                    "instruction": (
                        f"{'Walk' if first_mode == 'walk' else f'Take auto (₹{first_cost})'} to {start_station['name']} → "
                        f"Metro ({start_station['line']}) to {end_station['name']} (₹{metro_cost}) → "
                        f"{'Walk' if last_mode == 'walk' else f'Auto (₹{last_cost})'} to {dest_stop['name']}"
                    ),
                }
            ]
            # Also provide display sub-steps for rich UI breakdown
            multimodal_display_steps = []
            if first_mode == "walk":
                multimodal_display_steps.append(f"Walk {round(start_walk_km * 1000)}m from {origin_stop['name']} to {start_station['name']} (₹0)")
            else:
                multimodal_display_steps.append(f"Take Auto/Bus from {origin_stop['name']} to {start_station['name']} ({start_walk_km:.1f} km, ₹{first_cost})")
            multimodal_display_steps.append(f"Board Pune Metro ({start_station['line']}) from {start_station['name']} to {end_station['name']} ({metro_km:.1f} km, ₹{metro_cost})")
            if last_mode == "walk":
                multimodal_display_steps.append(f"Walk {round(end_walk_km * 1000)}m from {end_station['name']} to {dest_stop['name']} (₹0)")
            else:
                multimodal_display_steps.append(f"Take Auto/Bus from {end_station['name']} to {dest_stop['name']} ({end_walk_km:.1f} km, ₹{last_cost})")
            plans.append({
                "id": "pune_metro_mix",
                "title": "Pune Metro + Last-Mile Transit",
                "transport_mode": "multi_modal",
                "badge": "Fast Metro Mix",
                "total_cost_inr": first_cost + metro_cost + last_cost,
                "distance_km": round(start_walk_km + metro_km + end_walk_km, 1),
                "duration_minutes": max(10, round(start_walk_km * 4 + metro_km * 2.2 + end_walk_km * 4)),
                "summary": " → ".join(multimodal_display_steps),
                "display_steps": multimodal_display_steps,
                "legs": multimodal_legs,
            })

    # 3. Metered Auto Plan
    auto_legs: list[dict] = []
    for idx, (origin, dest) in enumerate(zip(stops, stops[1:])):
        seg_km = (raw_legs[idx]["distance_meters"] / 1000.0) if idx < len(raw_legs) else total_km / max(1, len(stops) - 1)
        seg_min = max(4, round(((raw_legs[idx]["duration_seconds"]) if idx < len(raw_legs) else total_min * 60 / max(1, len(stops) - 1)) / 60))
        fare = _metered_fare(seg_km, PUNE_AUTO_BASE_INR, PUNE_AUTO_INCLUDED_KM, PUNE_AUTO_RATE_PER_KM_INR) or 30
        auto_legs.append({
            "from_place_id": None if origin.get("id") == "current-location" else origin.get("id"),
            "to_place_id": None if dest.get("id") == "current-location" else dest.get("id"),
            "from_name": origin["name"],
            "to_name": dest["name"],
            "mode": "auto",
            "route_number": "RTA Meter",
            "cost_inr": fare,
            "distance_km": round(seg_km, 2),
            "duration_minutes": seg_min,
            "notes": f"Take metered auto from {origin['name']} to {dest['name']} ({seg_km:.1f} km, est. Rs.{fare})",
            "instruction": f"Take metered auto from {origin['name']} to {dest['name']} (~{seg_km:.1f} km, ₹{fare})",
        })
    plans.append({
        "id": "metered_auto",
        "title": "Metered Auto Rickshaw",
        "transport_mode": "metered_auto",
        "badge": "Door-to-Door",
        "total_cost_inr": sum(leg["cost_inr"] for leg in auto_legs),
        "distance_km": round(total_km, 1),
        "duration_minutes": total_min,
        "summary": " → ".join(leg["instruction"] for leg in auto_legs),
        "legs": auto_legs,
    })

    # 4. Metered Taxi Plan
    taxi_fare = metered_taxi_estimate(total_km)["fare_inr"]
    taxi_legs: list[dict] = []
    for idx, (origin, dest) in enumerate(zip(stops, stops[1:])):
        seg_km = (raw_legs[idx]["distance_meters"] / 1000.0) if idx < len(raw_legs) else total_km / max(1, len(stops) - 1)
        seg_min = max(4, round(((raw_legs[idx]["duration_seconds"]) if idx < len(raw_legs) else total_min * 60 / max(1, len(stops) - 1)) / 60))
        seg_fare = _metered_fare(seg_km, PUNE_TAXI_BASE_INR, PUNE_TAXI_INCLUDED_KM, PUNE_TAXI_RATE_PER_KM_INR) or 37
        taxi_legs.append({
            "from_place_id": None if origin.get("id") == "current-location" else origin.get("id"),
            "to_place_id": None if dest.get("id") == "current-location" else dest.get("id"),
            "from_name": origin["name"],
            "to_name": dest["name"],
            "mode": "taxi",
            "route_number": "RTA Cab",
            "cost_inr": seg_fare,
            "distance_km": round(seg_km, 2),
            "duration_minutes": seg_min,
            "notes": f"Take cab/taxi from {origin['name']} to {dest['name']} ({seg_km:.1f} km, est. Rs.{seg_fare})",
            "instruction": f"Take cab / taxi from {origin['name']} to {dest['name']} (~{seg_km:.1f} km, ₹{seg_fare})",
        })
    plans.append({
        "id": "metered_taxi",
        "title": "Cab / Metered Taxi",
        "transport_mode": "metered_taxi",
        "badge": "Comfort Direct",
        "total_cost_inr": sum(leg["cost_inr"] for leg in taxi_legs) if len(taxi_legs) > 1 else taxi_fare,
        "distance_km": round(total_km, 1),
        "duration_minutes": total_min,
        "summary": " → ".join(leg["instruction"] for leg in taxi_legs),
        "legs": taxi_legs,
    })

    return plans

