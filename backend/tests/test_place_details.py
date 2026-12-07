from contextlib import contextmanager

from app import places


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.query = ""
    def execute(self, query, params):
        self.query = " ".join(query.split())
    def fetchall(self):
        return self.rows
    def __enter__(self): return self
    def __exit__(self, *args): return False


class FakeConnection:
    def __init__(self, row):
        self.row = row
        self.query = ""
        self.last_cursor = None
    def execute(self, query, params):
        self.query = " ".join(query.split())
        return self
    def fetchone(self): return self.row
    def cursor(self):
        self.last_cursor = FakeCursor([self.row])
        return self.last_cursor
    def __enter__(self): return self
    def __exit__(self, *args): return False


def bind(monkeypatch, fake):
    @contextmanager
    def open_connection():
        yield fake
    monkeypatch.setattr(places, "connection", open_connection)


def test_explore_search_returns_available_source_backed_place_details(monkeypatch):
    row = {"id": "1", "name": "A real place", "category": "museum", "latitude": 18.5,
           "longitude": 73.8, "address": "A source address", "opening_hours": "Mo-Su 09:00-17:00",
           "website": "https://example.test", "phone": "+91 12345", "tags": ["museum"]}
    fake = FakeConnection(row)
    bind(monkeypatch, fake)
    result = places.search_places("A real place")
    assert result == [row]
    assert "p.opening_hours" in fake.last_cursor.query
    assert "p.website" in fake.last_cursor.query and "p.phone" in fake.last_cursor.query


def test_place_details_api_selects_hours_website_and_phone(monkeypatch):
    row = {"id": "1", "name": "A real place", "category": "museum", "latitude": 18.5,
           "longitude": 73.8, "address": "A source address", "opening_hours": "Mo-Su 09:00-17:00",
           "website": "https://example.test", "phone": "+91 12345", "tags": ["museum"], "image": None}
    fake = FakeConnection(row)
    bind(monkeypatch, fake)
    result = places.get_place("1")
    assert result["opening_hours"] and result["website"] and result["phone"]
    assert "p.opening_hours,p.website,p.phone" in fake.query
