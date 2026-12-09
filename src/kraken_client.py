"""Local read-only Kraken Spot REST client with per-request HMAC signing.

Why this exists: Kraken's private REST endpoints require every request to be
signed with an HMAC-SHA512 signature derived from the API private key (see
docs/research/kraken-api-signing.md). A hosted connector that can only attach
a static credential cannot do that, so this client runs locally as a broker,
holding the user's keys in a local .env file that is never committed.

READ-ONLY BY DESIGN: only query endpoints are implemented (Balance, Ledgers,
TradesHistory, OpenOrders) plus the public Ticker endpoint. There are no
trading or withdrawal methods. Use an API key that itself only has the
Query Funds / Query Ledger / Query Orders & Trades permissions enabled.

Usage:
    python -m src.kraken_client balance
    python -m src.kraken_client ledgers
    python -m src.kraken_client trades
    python -m src.kraken_client openorders
    python -m src.kraken_client ticker XBTUSD

Credentials come from the environment variables KRAKEN_API_KEY and
KRAKEN_API_SECRET, or from a .env file in the project root (environment
variables take precedence).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import requests

BASE_URL = "https://api.kraken.com"
PRIVATE_PATH = "/0/private/"
PUBLIC_PATH = "/0/public/"

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_ENV_FILE = _PROJECT_ROOT / ".env"


class KrakenAPIError(RuntimeError):
    """Raised when Kraken returns a non-empty ``error`` array."""


def _load_env_file(path: Path) -> dict:
    """Parse a simple KEY=VALUE .env file. Missing file -> empty dict."""
    values = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def kraken_sign(urlpath: str, data: dict, secret: str) -> str:
    """Compute the API-Sign header for a private request.

    API-Sign = base64(HMAC-SHA512(urlpath + SHA256(nonce + POST_data),
                                  base64_decode(secret)))
    where POST_data is the form-encoded body including the nonce. ``data``
    must contain "nonce" and be ordered exactly as it will be sent.
    """
    post_data = urllib.parse.urlencode(data)
    encoded = (str(data["nonce"]) + post_data).encode()
    message = urlpath.encode() + hashlib.sha256(encoded).digest()
    mac = hmac.new(base64.b64decode(secret), message, hashlib.sha512)
    return base64.b64encode(mac.digest()).decode()


class KrakenClient:
    """Read-only Kraken Spot REST client.

    Parameters default to the KRAKEN_API_KEY / KRAKEN_API_SECRET environment
    variables, falling back to the project .env file.
    """

    def __init__(
        self,
        api_key: str | None = None,
        api_secret: str | None = None,
        env_file: str | Path | None = None,
        base_url: str = BASE_URL,
        timeout: float = 15.0,
        session: requests.Session | None = None,
    ) -> None:
        file_values = _load_env_file(Path(env_file) if env_file else _DEFAULT_ENV_FILE)
        self.api_key = api_key or os.environ.get("KRAKEN_API_KEY") or file_values.get("KRAKEN_API_KEY")
        self.api_secret = (
            api_secret or os.environ.get("KRAKEN_API_SECRET") or file_values.get("KRAKEN_API_SECRET")
        )
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self._nonce_lock = threading.Lock()
        self._last_nonce = 0

    # -- internals ---------------------------------------------------------

    def _nonce(self) -> int:
        """Monotonic nonce: current time in ms, always > the previous one."""
        with self._nonce_lock:
            now_ms = time.time_ns() // 1_000_000
            self._last_nonce = max(now_ms, self._last_nonce + 1)
            return self._last_nonce

    def _require_credentials(self) -> None:
        if not self.api_key or not self.api_secret:
            raise KrakenAPIError(
                "Missing credentials: set KRAKEN_API_KEY and KRAKEN_API_SECRET "
                "in the environment or in the project .env file."
            )

    @staticmethod
    def _unwrap(payload: dict):
        errors = payload.get("error") or []
        if errors:
            raise KrakenAPIError("; ".join(str(e) for e in errors))
        return payload.get("result")

    # -- transport ---------------------------------------------------------

    def query_private(self, method: str, params: dict | None = None):
        """Signed POST to /0/private/<method>. Returns the ``result`` value."""
        self._require_credentials()
        urlpath = PRIVATE_PATH + method
        data = {"nonce": self._nonce()}
        if params:
            data.update(params)
        body = urllib.parse.urlencode(data)
        headers = {
            "API-Key": self.api_key,
            "API-Sign": kraken_sign(urlpath, data, self.api_secret),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        response = self.session.post(
            self.base_url + urlpath, data=body, headers=headers, timeout=self.timeout
        )
        response.raise_for_status()
        return self._unwrap(response.json())

    def query_public(self, method: str, params: dict | None = None):
        """Unsigned GET to /0/public/<method>. Returns the ``result`` value."""
        response = self.session.get(
            self.base_url + PUBLIC_PATH + method, params=params or {}, timeout=self.timeout
        )
        response.raise_for_status()
        return self._unwrap(response.json())

    # -- read-only private endpoints ---------------------------------------

    def get_balance(self):
        """POST /0/private/Balance — asset balances (Query Funds)."""
        return self.query_private("Balance")

    def get_ledgers(self, **params):
        """POST /0/private/Ledgers — ledger entries (Query Ledger)."""
        return self.query_private("Ledgers", params or None)

    def get_trades_history(self, **params):
        """POST /0/private/TradesHistory — trade history (Query Orders & Trades)."""
        return self.query_private("TradesHistory", params or None)

    def get_open_orders(self, **params):
        """POST /0/private/OpenOrders — open orders (Query Orders & Trades)."""
        return self.query_private("OpenOrders", params or None)

    # -- public endpoints ----------------------------------------------------

    def get_ticker(self, pair: str):
        """GET /0/public/Ticker?pair=<pair> — no authentication required."""
        return self.query_public("Ticker", {"pair": pair})


_COMMANDS = {
    "balance": lambda c: c.get_balance(),
    "ledgers": lambda c: c.get_ledgers(),
    "trades": lambda c: c.get_trades_history(),
    "openorders": lambda c: c.get_open_orders(),
}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__.split("Usage:")[1].strip(), file=sys.stderr)
        return 2
    command = args[0].lower()
    client = KrakenClient()
    try:
        if command == "ticker":
            if len(args) != 2:
                print("usage: python -m src.kraken_client ticker <pair>", file=sys.stderr)
                return 2
            result = client.get_ticker(args[1])
        elif command in _COMMANDS:
            result = _COMMANDS[command](client)
        else:
            print(f"unknown command: {command}", file=sys.stderr)
            print("commands: balance, ledgers, trades, openorders, ticker <pair>", file=sys.stderr)
            return 2
    except (KrakenAPIError, requests.RequestException) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
