"""Insert clearly labelled demo profiles and planned/completed sample itineraries.

Safe to rerun: this script only inserts/upserts demo rows with stable keys.
It never creates visits or modifies existing real user accounts or trips.
"""
import json
import math
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import connection
from app.routing import get_route_sync

PROFILES = [
    {"key": "ava", "name": "Ava (demo)", "email": "demo-ava@travelingfox.local", "style": "friends", "pace": "relaxed", "categories": ["park", "museum"]},
    {"key": "kabir", "name": "Kabir (demo)", "email": "demo-kabir@travelingfox.local", "style": "solo", "pace": "packed", "categories": ["historic_site", "artwork"]},
    {"key": "meera", "name": "Meera (demo)", "email": "demo-meera@travelingfox.local", "style": "family", "pace": "relaxed", "categories": ["garden", "attraction"]},
    {"key": "rohan", "name": "Rohan (demo)", "email": "demo-rohan@travelingfox.local", "style": "solo", "pace": "packed", "categories": ["cafe", "museum"]},
    {"key": "priya", "name": "Priya (demo)", "email": "demo-priya@travelingfox.local", "style": "friends", "pace": "relaxed", "categories": ["park", "place_of_worship"]},
    {"key": "aarav", "name": "Aarav (demo)", "email": "demo-aarav@travelingfox.local", "style": "couple", "pace": "relaxed", "categories": ["historic_site", "restaurant"]},
]

TRIPS = [
    {
        "key": "demo-heritage-walk-v1",
        "owner": "ava",
        "status": "completed",
        "title": "Old Pune heritage loop · demo",
        "description": "Illustrative sample itinerary using existing Pune place records. Walk and short transit across central peth landmarks.",
        "places": ["Shaniwar Wada", "Raja Dinkar Kelkar Museum", "Sarasbaug"],
        "transport_mode": "multi_modal",
        "other_costs_inr": 0,
        "fare_estimate_source": "Sample Pune traveler log (walk + metered auto)",
        "legs": [
            {"mode": "walk", "cost_inr": 0, "notes": "Walk 1.1 km south through Budhwar Peth to Raja Dinkar Kelkar Museum (₹0 fare, ~14 min)"},
            {"mode": "auto", "cost_inr": 35, "notes": "Take metered auto from Kelkar Museum via Bajirao Road to Sarasbaug (₹35 fare, ~10 min)"},
        ],
    },
    {
        "key": "demo-gardens-day-v1",
        "owner": "meera",
        "status": "planned",
        "title": "A green Pune afternoon · demo",
        "description": "Planned sample itinerary assembled from the local Pune POI dataset with PMPML bus & auto steps.",
        "places": ["Empress Botanical Garden", "Bund Garden", "Aga Khan Palace"],
        "transport_mode": "pmpml_bus",
        "other_costs_inr": 0,
        "fare_estimate_source": "Sample PMPML bus + auto stage estimate",
        "legs": [
            {"mode": "bus", "cost_inr": 20, "notes": "Take PMPML Bus from Empress Garden / Race Course towards Bund Garden (₹20 fare, ~16 min)"},
            {"mode": "auto", "cost_inr": 45, "notes": "Take auto rickshaw across Yerwada bridge from Bund Garden to Aga Khan Palace (₹45 fare, ~10 min)"},
        ],
    },
    {
        "key": "demo-city-art-v1",
        "owner": "kabir",
        "status": "completed",
        "title": "Pune landmarks and caves · demo",
        "description": "Illustrative sample itinerary connecting historic Shaniwar Wada, Pataleshwar caves, and FC Road gardens.",
        "places": ["Shaniwar Wada", "Pataleshwar cave temple", "Fergusson College Botanical Garden"],
        "transport_mode": "multi_modal",
        "other_costs_inr": 0,
        "fare_estimate_source": "Sample PMPML + walking log",
        "legs": [
            {"mode": "bus", "cost_inr": 10, "notes": "Take PMPML Bus across Balgandharva / JM Road from Shaniwar Wada to Pataleshwar Caves (₹10 fare, ~8 min)"},
            {"mode": "walk", "cost_inr": 0, "notes": "Walk 1.2 km along Fergusson College Road to FC Botanical Garden (₹0 fare, ~15 min)"},
        ],
    },
    {
        "key": "demo-upper-indira-shivajinagar-v1",
        "owner": "rohan",
        "status": "completed",
        "title": "Upper Indira Nagar to Shivajinagar · demo",
        "description": "Illustrative commuter & explorer route: bus from Upper Indira Nagar to Swargate, then Metro or bus onward to Shivajinagar.",
        "places": ["Shani Maruti Temple", "Shrimant Bhairavsingh Ghorpade Udyan", "Sawai Gandharva Smarak"],
        "transport_mode": "multi_modal",
        "other_costs_inr": 0,
        "fare_estimate_source": "PMPML Bus + Pune Metro Purple Line",
        "legs": [
            {"mode": "bus", "cost_inr": 20, "notes": "Take PMPML Bus (Route 24 / 25) from Upper Indira Nagar stop with ₹20 fare to reach Swargate (~18 min)"},
            {"mode": "metro", "cost_inr": 20, "notes": "From Swargate, take Pune Metro Purple Line (or PMPML Bus 50) to Shivajinagar with ₹20 fare (~12 min)"},
        ],
    },
    {
        "key": "demo-station-kp-viman-v1",
        "owner": "priya",
        "status": "planned",
        "title": "Pune Station to Koregaon Park & Viman Nagar · demo",
        "description": "Planned East Pune café and park hop using Pune Metro Aqua Line and short auto connector.",
        "places": ["Jayprakash Narayan Udyan", "Osho Teerth Park", "Udaan Biodiversity Park"],
        "transport_mode": "multi_modal",
        "other_costs_inr": 0,
        "fare_estimate_source": "Pune Metro Aqua Line + RTA metered auto",
        "legs": [
            {"mode": "metro", "cost_inr": 15, "notes": "Take Pune Metro Aqua Line from Pune Railway Station towards Bund Garden (₹15 fare), walk to Koregaon Park"},
            {"mode": "auto", "cost_inr": 55, "notes": "Take metered auto from Koregaon Park along Nagar Road to Udaan Biodiversity Park, Viman Nagar (₹55 fare)"},
        ],
    },
    {
        "key": "demo-kothrud-parvati-sarasbaug-v1",
        "owner": "aarav",
        "status": "completed",
        "title": "Kothrud to Sarasbaug & Parvati · demo",
        "description": "Illustrative morning route from Kothrud across Paud/Tilak corridor to Sarasbaug and Parvati Hill.",
        "places": ["Cafe Durga", "Sarasbaug", "Parvati"],
        "transport_mode": "pmpml_bus",
        "other_costs_inr": 0,
        "fare_estimate_source": "PMPML Bus + walking trail",
        "legs": [
            {"mode": "bus", "cost_inr": 20, "notes": "Take PMPML Bus 82 from Kothrud towards Swargate and alight at Sarasbaug (₹20 fare, ~22 min)"},
            {"mode": "walk", "cost_inr": 0, "notes": "Walk 1.1 km from Sarasbaug footbridge up to Parvati Hill steps (₹0 fare, ~14 min)"},
        ],
    },
    {
        "key": "demo-swargate-dagdusheth-shaniwar-v1",
        "owner": "rohan",
        "status": "completed",
        "title": "Swargate to Dagdusheth & Shaniwar Wada · demo",
        "description": "Illustrative old-city transit route from Swargate hub into Budhwar Peth and Shaniwar Wada.",
        "places": ["Shrimant Bhairavsingh Ghorpade Udyan", "Shreemant Dagdusheth Halwai Ganpati Mandir", "Shaniwar Wada"],
        "transport_mode": "multi_modal",
        "other_costs_inr": 0,
        "fare_estimate_source": "Pune Metro Purple Line + walk",
        "legs": [
            {"mode": "metro", "cost_inr": 15, "notes": "Take Pune Metro Purple Line from Swargate to Mandai / Kasba Peth (₹15 fare), walk 3 min to Dagdusheth Temple"},
            {"mode": "walk", "cost_inr": 0, "notes": "Walk 450 m north along Shivaji Road to Shaniwar Wada main gate (₹0 fare, ~6 min)"},
        ],
    },
]


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, h)))


def _resolve_road_route(places_seq: list[dict]) -> dict:
    points = [(float(p["longitude"]), float(p["latitude"])) for p in places_seq]
    try:
        route = get_route_sync(points)
        if route.get("geometry", {}).get("type") == "LineString" and len(route["geometry"].get("coordinates") or []) >= 2:
            return route
    except Exception:
        pass
    total_m = 0.0
    for a, b in zip(places_seq, places_seq[1:]):
        total_m += _haversine_m(float(a["latitude"]), float(a["longitude"]), float(b["latitude"]), float(b["longitude"])) * 1.25
    total_m = round(max(600.0, total_m), 1)
    return {
        "geometry": {"type": "LineString", "coordinates": [[float(p["longitude"]), float(p["latitude"])] for p in places_seq]},
        "distance_meters": total_m,
        "duration_seconds": round(total_m / 6.1, 1),
    }


def main():
    with connection() as conn:
        with conn.transaction():
            categories = {row["category"] for row in conn.execute("SELECT DISTINCT category FROM public.places WHERE category IS NOT NULL").fetchall()}
            selected_places = {}
            for trip in TRIPS:
                for name in trip["places"]:
                    if name not in selected_places:
                        row = conn.execute(
                            "SELECT id::text AS id, name, latitude, longitude FROM public.places WHERE LOWER(name)=LOWER(%s) ORDER BY id LIMIT 1",
                            (name,),
                        ).fetchone()
                        if not row:
                            raise RuntimeError(f"Required real place is missing from public.places: {name}. No demo rows were inserted.")
                        selected_places[name] = row
            for profile in PROFILES:
                missing = set(profile["categories"]) - categories
                if missing:
                    raise RuntimeError(f"Demo preference categories are absent from public.places: {sorted(missing)}")

            user_ids = {}
            for profile in PROFILES:
                conn.execute("""
                  INSERT INTO public.users(display_name,email,password_hash,onboarding_complete,is_demo)
                  VALUES (%s,%s,NULL,TRUE,TRUE) ON CONFLICT DO NOTHING
                """, (profile["name"], profile["email"]))
                row = conn.execute("SELECT id FROM public.users WHERE LOWER(email)=LOWER(%s) AND is_demo=TRUE", (profile["email"],)).fetchone()
                user_ids[profile["key"]] = row["id"]
                conn.execute("INSERT INTO public.user_preferences(user_id,travel_style,preferred_pace) VALUES (%s,%s,%s) ON CONFLICT(user_id) DO NOTHING", (row["id"], profile["style"], profile["pace"]))
                for category in profile["categories"]:
                    conn.execute("INSERT INTO public.user_interest_categories(user_id,category) VALUES (%s,%s) ON CONFLICT DO NOTHING", (row["id"], category))

            seeded_trip_ids = []
            for trip in TRIPS:
                places_seq = [selected_places[name] for name in trip["places"]]
                ids = [p["id"] for p in places_seq]
                route_info = _resolve_road_route(places_seq)

                legs_payload = []
                for idx, (a, b) in enumerate(zip(places_seq, places_seq[1:])):
                    spec = trip["legs"][idx]
                    seg_km = round(max(0.4, _haversine_m(float(a["latitude"]), float(a["longitude"]), float(b["latitude"]), float(b["longitude"])) * 1.25 / 1000.0), 2)
                    legs_payload.append({
                        "from_place_id": a["id"],
                        "to_place_id": b["id"],
                        "from_name": a["name"],
                        "to_name": b["name"],
                        "mode": spec["mode"],
                        "cost_inr": spec["cost_inr"],
                        "distance_km": seg_km,
                        "duration_minutes": max(5, round(seg_km * 3.2)),
                        "notes": spec["notes"],
                        "instruction": spec["notes"],
                    })

                est_cost = sum(float(l["cost_inr"]) for l in legs_payload)
                actual_cost = est_cost if trip["status"] == "completed" else None

                row = conn.execute("""
                  INSERT INTO public.trips(
                    owner_id,title,description,status,visibility,start_place_id,end_place_id,
                    transport_mode,estimated_transport_cost_inr,actual_transport_cost_inr,
                    other_costs_inr,fare_estimate_source,route_geometry,route_distance_meters,route_duration_seconds,
                    legs,demo_key
                  )
                  SELECT %s,%s,%s,%s,'public',start_place.id,end_place.id,
                         %s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s::jsonb,%s
                  FROM public.places start_place,public.places end_place
                  WHERE start_place.id::text=%s AND end_place.id::text=%s
                  ON CONFLICT(demo_key) DO UPDATE SET
                    owner_id=EXCLUDED.owner_id,
                    title=EXCLUDED.title,
                    description=EXCLUDED.description,
                    status=EXCLUDED.status,
                    visibility=EXCLUDED.visibility,
                    start_place_id=EXCLUDED.start_place_id,
                    end_place_id=EXCLUDED.end_place_id,
                    transport_mode=EXCLUDED.transport_mode,
                    estimated_transport_cost_inr=EXCLUDED.estimated_transport_cost_inr,
                    actual_transport_cost_inr=EXCLUDED.actual_transport_cost_inr,
                    other_costs_inr=EXCLUDED.other_costs_inr,
                    fare_estimate_source=EXCLUDED.fare_estimate_source,
                    route_geometry=EXCLUDED.route_geometry,
                    route_distance_meters=EXCLUDED.route_distance_meters,
                    route_duration_seconds=EXCLUDED.route_duration_seconds,
                    legs=EXCLUDED.legs,
                    updated_at=NOW()
                  RETURNING id
                """, (
                    user_ids[trip["owner"]], trip["title"], trip["description"], trip["status"],
                    trip["transport_mode"], est_cost, actual_cost,
                    trip["other_costs_inr"], trip["fare_estimate_source"],
                    json.dumps(route_info["geometry"]), route_info["distance_meters"], route_info["duration_seconds"],
                    json.dumps(legs_payload), trip["key"], ids[0], ids[-1],
                )).fetchone()
                trip_id = row["id"]
                seeded_trip_ids.append(trip_id)

                conn.execute("DELETE FROM public.trip_stops WHERE trip_id=%s", (trip_id,))
                for order, place_id in enumerate(ids):
                    stop_type = "start" if order == 0 else "end" if order == len(ids) - 1 else "intermediate"
                    conn.execute(
                        "INSERT INTO public.trip_stops(trip_id,place_id,stop_order,stop_type) SELECT %s,id,%s,%s FROM public.places WHERE id::text=%s",
                        (trip_id, order, stop_type, place_id),
                    )

            # Seed sample reactions from demo profiles so community routes feel engaging
            reaction_choices = ["heart", "fire", "clap"]
            demo_id_list = list(user_ids.values())
            for idx, tid in enumerate(seeded_trip_ids):
                for offset in range(2):
                    reactor_id = demo_id_list[(idx + offset) % len(demo_id_list)]
                    conn.execute("""
                      INSERT INTO public.trip_reactions(trip_id, user_id, reaction)
                      VALUES (%s, %s, %s) ON CONFLICT (trip_id, user_id) DO NOTHING
                    """, (tid, reactor_id, reaction_choices[(idx + offset) % len(reaction_choices)]))

    print(f"Seeded {len(PROFILES)} labelled demo profiles and {len(TRIPS)} complete multi-leg Pune itineraries using existing places.")


if __name__ == "__main__":
    main()
