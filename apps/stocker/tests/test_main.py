import datetime

import pytest
import requests

import main

QUOTE = {"c": 123.45, "d": -1.5, "t": 1767214800}


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self.body = body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")

    def json(self):
        return self.body


class FakeConnection:
    def __init__(self, error=None):
        self.error = error
        self.rows = []
        self.closed = False

    def run(self, sql, **params):
        if self.error:
            raise self.error
        self.rows.append(params)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def env(monkeypatch):
    for name in main.REQUIRED_ENV:
        monkeypatch.setenv(name, "test")
    monkeypatch.setenv("STOCK_SYMBOL", "NVDA")


@pytest.fixture
def api(monkeypatch):
    """Set the API response; returns the arguments each request was made with."""
    def set_response(response):
        calls = []

        def get(url, **kwargs):
            calls.append(kwargs)
            if isinstance(response, Exception):
                raise response
            return response

        monkeypatch.setattr(main.requests, "get", get)
        return calls
    return set_response


@pytest.fixture
def db(monkeypatch):
    def set_connection(connection):
        monkeypatch.setattr(main.pg8000.native, "Connection", lambda *a, **k: connection)
        return connection
    return set_connection


def test_stores_quote_in_utc(api, db):
    calls = api(FakeResponse(body=QUOTE))
    connection = db(FakeConnection())

    assert main.main() == 0
    assert connection.rows == [{
        "s": "NVDA", "c": 123.45, "d": -1.5,
        "t": datetime.datetime(2025, 12, 31, 21, 0, tzinfo=datetime.timezone.utc),
    }]
    assert connection.closed
    assert calls[0]["timeout"] == main.TIMEOUT_SECONDS


@pytest.mark.parametrize("response", [
    FakeResponse(status=401),
    FakeResponse(status=429),
    FakeResponse(body={"c": 0, "d": None, "t": 0}),
    FakeResponse(body={}),
    requests.Timeout("timed out"),
])
def test_bad_quote_fails_without_writing(api, db, response):
    api(response)
    connection = db(FakeConnection())

    assert main.main() == 1
    assert connection.rows == []


def test_database_error_fails_and_closes_connection(api, db):
    api(FakeResponse(body=QUOTE))
    connection = db(FakeConnection(error=RuntimeError("insert failed")))

    assert main.main() == 1
    assert connection.closed


def test_missing_variable_is_named(monkeypatch, capsys):
    monkeypatch.delenv("API_KEY")

    assert main.main() == 1
    assert "API_KEY" in capsys.readouterr().err
