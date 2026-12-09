# kraken-muse-connector

Local Kraken API broker for Muse — signed, **read-only** API access, modeled on the
BCB Pix API broker pattern.

**Repo:** https://github.com/VeigaPunk/kraken-muse-connector

## Why this exists

Muse's hosted connectors authenticate with a static key or OAuth token. Kraken's
REST API instead requires **every private request to be signed** (HMAC-SHA512 over
the path, a SHA-256 of nonce + body, keyed by the base64-decoded API secret).
A static credential can't reproduce that signature in transit, so the hosted
connector route is impossible by design — verified, not assumed.

The fix is the same architecture Brazil's Pix ecosystem is forced into: a
**broker** holds the credentials and signs; clients call the broker, never the
API directly. See the foundational research below.

## Architecture

```
Muse ──calls──▶ local broker (this repo) ──signs + calls──▶ api.kraken.com
                     holds KRAKEN_API_KEY / KRAKEN_API_SECRET
                     in a local .env (never committed)
```

- Read-only by design: the client exposes Balance, Ledgers, TradesHistory and
  OpenOrders. There are no trading, deposit or withdrawal methods.
- Use a Kraken API key with only *Query Funds / Query Orders & Trades /
  Query Ledger* permissions enabled.

## Foundational research

- [docs/research/drex-repo-pattern.md](docs/research/drex-repo-pattern.md) —
  **the foundation.** This connector is modeled directly on Joao's drex repo
  ([github.com/VeigaPunk/drex](https://github.com/VeigaPunk/drex)): a broker
  server holding all credentials, scoped read-only tokens for agents
  (`drx_read_`), a contract doc as the single source of truth, append-only
  reads keyed by the payment system's own ids — mapped 1:1 to Kraken.
- [docs/research/kraken-api-signing.md](docs/research/kraken-api-signing.md) —
  Kraken's REST authentication and signing spec, sourced from Kraken's docs.
- Background context: [docs/research/drex-pix-api.md](docs/research/drex-pix-api.md)
  (the BCB API Pix spec) and
  [docs/research/pix-app-integration-patterns.md](docs/research/pix-app-integration-patterns.md)
  (Pix app-integration patterns).

## Usage

```bash
cp .env.example .env   # fill in a read-only Kraken API key pair
pip install -r requirements.txt
python -m src.kraken_client balance
python -m src.kraken_client ledgers
python -m src.kraken_client trades
python -m src.kraken_client openorders
python -m src.kraken_client ticker XBTUSD   # public, no key needed
```

## Tests

```bash
python3 tests/test_signing.py
```

The signing test reproduces Kraken's official published API-Sign test vector
exactly, plus nonce-monotonicity and read-only-surface checks.

## Status

- Signing verified against Kraken's official test vector (4/4 tests pass).
- Public endpoints verified live. Private endpoints await the user's read-only
  API key in `.env` (key creation is a manual, user-only step on kraken.com).
