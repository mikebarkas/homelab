import datetime
import sys
from os import environ

import pg8000.native
import requests

QUOTE_URL = "https://finnhub.io/api/v1/quote"
REQUIRED_ENV = ("PGUSER", "PGPASSWORD", "PGDATABASE", "API_KEY", "STOCK_SYMBOL")
TIMEOUT_SECONDS = 10


def fetch_quote(symbol, api_key):
    """Return (current, change, time) for a symbol, or raise if there is no usable quote."""
    response = requests.get(
        QUOTE_URL,
        params={"symbol": symbol},
        headers={"X-Finnhub-Token": api_key},
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    quote = response.json()

    # c=current, d=change, dp=percent change, h=high, l=low, t=timestamp
    # An unknown symbol returns 200 with zeros, so check the values too.
    if not quote.get("c") or not quote.get("t"):
        raise ValueError(f"No quote returned for {symbol}")

    # Finnhub t is a Unix timestamp; keep it in UTC and store as timestamptz.
    quote_time = datetime.datetime.fromtimestamp(quote["t"], tz=datetime.timezone.utc)
    return quote["c"], quote["d"], quote_time


def save_quote(symbol, current, change, quote_time):
    connection = pg8000.native.Connection(
        environ["PGUSER"],
        password=environ["PGPASSWORD"],
        host=environ.get("PGHOST", "localhost"),
        port=int(environ.get("PGPORT", "5432")),
        database=environ["PGDATABASE"],
        ssl_context=False,
        timeout=TIMEOUT_SECONDS,
    )
    try:
        # Pre-market and after-hours runs return the same t; skip those duplicates.
        connection.run(
            "insert into stock (symbol, current, change, timestamp) values (:s, :c, :d, :t) "
            "on conflict (symbol, timestamp) do nothing",
            s=symbol, c=current, d=change, t=quote_time)
    finally:
        connection.close()


def main():
    missing = [name for name in REQUIRED_ENV if not environ.get(name)]
    if missing:
        print(f"Missing environment variables: {', '.join(missing)}", file=sys.stderr)
        return 1

    symbol = environ["STOCK_SYMBOL"]
    try:
        current, change, quote_time = fetch_quote(symbol, environ["API_KEY"])
        save_quote(symbol, current, change, quote_time)
    except Exception as e:
        # A non-zero exit is how Kubernetes knows the job failed.
        print(f"Stocker failed for {symbol}: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    # Also true when the row was a duplicate and the insert was skipped.
    print(f"{symbol} {current} at {quote_time.isoformat()} is in the database")
    return 0


if __name__ == "__main__":
    sys.exit(main())
