from app.spatial import distance_to_route, haversine


def test_distance_to_route_near_middle_of_segment():
    route = [[73.85, 18.52], [73.86, 18.52]]
    assert distance_to_route((73.855, 18.52), route) < 1


def test_distance_to_route_is_in_metres():
    route = [[73.85, 18.52], [73.86, 18.52]]
    assert 950 < distance_to_route((73.855, 18.529), route) < 1050


def test_distance_to_single_point_route():
    assert 100 < distance_to_route((73.851, 18.52), [[73.85, 18.52]]) < 120


def test_haversine_is_symmetric():
    a, b = (73.85, 18.52), (73.86, 18.52)
    assert abs(haversine(a, b) - haversine(b, a)) < 1e-8
