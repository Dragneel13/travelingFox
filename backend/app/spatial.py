"""Small-dataset route proximity calculations; coordinates are lon/lat."""
from math import cos, radians, sin, sqrt

EARTH_RADIUS_M = 6_371_008.8


def haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon1, lat1 = map(radians, a)
    lon2, lat2 = map(radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * sqrt(h)


def point_segment_distance(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> float:
    """Approximate local metric projection, accurate for city-scale segments."""
    ref_lat = radians((point[1] + start[1] + end[1]) / 3)
    scale_x = EARTH_RADIUS_M * cos(ref_lat) * radians(1)
    scale_y = EARTH_RADIUS_M * radians(1)
    px, py = point[0] * scale_x, point[1] * scale_y
    ax, ay = start[0] * scale_x, start[1] * scale_y
    bx, by = end[0] * scale_x, end[1] * scale_y
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = 0 if denom == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / denom))
    return sqrt((px - (ax + t * dx)) ** 2 + (py - (ay + t * dy)) ** 2)


def distance_to_route(point: tuple[float, float], coordinates: list[list[float]]) -> float:
    if not coordinates:
        return float("inf")
    if len(coordinates) == 1:
        return haversine(point, tuple(coordinates[0]))
    return min(point_segment_distance(point, tuple(a), tuple(b)) for a, b in zip(coordinates, coordinates[1:]))

