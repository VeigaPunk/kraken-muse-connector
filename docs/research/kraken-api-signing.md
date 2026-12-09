# Kraken Spot REST API — Authentication & Request Signing

Research notes for the `kraken-muse-connector` local broker. Everything below is
sourced from Kraken's official documentation and support pages, cited inline.
Pages were opened and read directly on 2026-12-08.

Primary sources:

- Spot REST Authentication guide — https://docs.kraken.com/api/docs/guides/spot-rest-auth
- Support: "What is the authentication algorithm for private endpoints?" — https://support.kraken.com/au/articles/360029054811
- Spot REST Rate Limits — https://docs.kraken.com/exchange/guides/rest/ratelimits
- Support: "What are the API rate limits?" — https://support.kraken.com/hc/en-us/articles/206548367-What-are-the-REST-API-rate-limits-
- Quickstart (base URL and first authenticated call) — https://docs.kraken.com/home/guides/quickstart

Base URL for Spot REST: `https://api.kraken.com` (quickstart). Private
endpoints live under `/0/private/<Method>`, public ones under
`/0/public/<Method>`.

## Why this client exists

Kraken's private REST endpoints do **not** accept a static bearer token. Every
request must be individually signed with an HMAC-SHA512 signature derived from
the API private key. A hosted connector that can only attach a fixed key/header
cannot reproduce that per-request signature, which is why this client runs
locally as a broker holding the keys in a local `.env` file.

## Authentication parameters

Per the Spot REST Authentication guide
(https://docs.kraken.com/api/docs/guides/spot-rest-auth), private requests use:

| Parameter | Where | Value |
|---|---|---|
| `API-Key` | HTTP header | The **public** key of the API key pair. |
| `API-Sign` | HTTP header | The HMAC-SHA512 signature described below. |
| `nonce` | POST body parameter | Always-increasing unsigned 64-bit integer (see nonce rules). |
| `otp` | POST body parameter | Only required if additional 2FA is configured for the API key. |

The **private** key is never sent over the wire; it is only used locally to
compute `API-Sign`.

## The signing algorithm

From the authentication guide, `API-Sign` is:

```
API-Sign = base64( HMAC-SHA512( URI_path + SHA256(nonce + POST_data),
                                base64_decode(private_key) ) )
```

Step by step (also spelled out in the support article
https://support.kraken.com/au/articles/360029054811):

1. Build the POST data as form-encoded name/value pairs, with `nonce` included:
   e.g. `nonce=1616492376594&ordertype=limit&pair=XBTUSD&...`
2. Concatenate the nonce (as a string) with the POST data string, and compute
   the **SHA256** hash of that concatenation. Keep the raw 32-byte digest.
3. Prepend the URI path — the part of the URL starting with `/0/private`
   (e.g. `/0/private/Balance`) — to the SHA256 digest.
4. Compute **HMAC-SHA512** over that message, keyed with the **base64-decoded**
   private key.
5. **Base64-encode** the HMAC digest; that string is the `API-Sign` header.

Critical details:

- The exact byte string you sign must be the exact body you send. Any change
  in parameter order, encoding, or whitespace produces a different signature.
- The URI path in the signature excludes scheme and host — it starts at
  `/0/private`.

### Official worked example (test vector)

The authentication guide publishes a complete example so implementations can
verify themselves (https://docs.kraken.com/api/docs/guides/spot-rest-auth):

| Field | Value |
|---|---|
| Private Key | `kQH5HW/8p1uGOVjbgWA7FunAmGO8lsSUXNsu3eow76sz84Q18fWxnyRzBHCd3pd5nE9qa99HAZtuZuj6F1huXg==` |
| Nonce | `1616492376594` |
| Encoded Payload | `nonce=1616492376594&ordertype=limit&pair=XBTUSD&price=37500&type=buy&volume=1.25` |
| URI Path | `/0/private/AddOrder` |
| Expected API-Sign | `4/dpxb3iT4tp/ZCVEwSnEsLxx0bqyhLpdfOpc6fn7OR8+UClSV5n9E6aSS8MPtnRfp32bAb0nmbRn6H8ndwLUQ==` |

This exact vector is asserted in `tests/test_signing.py`. (The example is for
`AddOrder` because that is what the guide uses; the connector itself never
calls trading endpoints — the vector only proves the signing code is correct.)

## Nonce rules

From the authentication guide's nonce section:

- The nonce is an **always increasing, unsigned 64-bit integer**, unique per
  request **for a given API key**.
- The usual generation method is a UNIX timestamp in **milliseconds**.
- A nonce can never be reset to a lower value for that key. If a client ever
  emits a nonce lower than one already used, subsequent requests fail with
  `EAPI:Invalid nonce` until real nonces catch up.
- Too many invalid-nonce requests can result in **temporary bans**. Causes
  include sharing one API key across processes (out-of-order arrival) and
  system clock drift.
- An optional **nonce window** can be configured on the key to tolerate small
  out-of-order gaps.

Implementation consequence: this client generates nonces from a monotonic
source — current time in milliseconds, but never less than
`previous_nonce + 1` within the process — and the key must not be shared with
another concurrently running client.

## Private endpoints used by this connector (read-only)

All are `POST https://api.kraken.com/0/private/<Method>` with the headers and
signed body described above. Method names per Kraken's API method list (see
the support REST client article
https://support.kraken.com/articles/6814153290004-rest-api-command-line-client-nodejs-
and the quickstart's Balance example):

| Client method | Kraken endpoint | Purpose | Key permission needed |
|---|---|---|---|
| `get_balance()` | `Balance` | Asset balances | Query Funds |
| `get_ledgers()` | `Ledgers` | Ledger entries (deposits, withdrawals, trades, fees) | Query Ledger |
| `get_trades_history()` | `TradesHistory` | Past trade history | Query Orders & Trades |
| `get_open_orders()` | `OpenOrders` | Currently open orders | Query Orders & Trades |

There are deliberately **no** trading (`AddOrder`, `CancelOrder`, …) or
funding (`Withdraw`, …) methods in this client: it is read-only by design, and
the API key used with it should be created with only the query permissions
above enabled.

Public market data needs no authentication: `get_ticker()` calls
`GET https://api.kraken.com/0/public/Ticker?pair=<pair>`.

## Rate limits

Spot private (account management) REST calls are limited per API key by a
**call counter** (Spot REST Rate Limits,
https://docs.kraken.com/exchange/guides/rest/ratelimits):

- The counter starts at 0 and decays back down over time.
- **Ledger/trade history calls increase the counter by 2**; all other calls
  increase it by 1 (trading calls use a separate matching-engine limiter).
- Tier limits: Starter — max counter 15, decay −0.33/sec; Intermediate —
  max 20, decay −0.5/sec; Pro — max 20, decay −1/sec.
- Exceeding the max yields `EAPI:Rate limit exceeded`; too many concurrent
  requests can yield `EService: Throttled: <unix timestamp>`.

⚠️ **Source discrepancy (unresolved):** Kraken's support article "What are the
API rate limits?"
(https://support.kraken.com/hc/en-us/articles/206548367-What-are-the-REST-API-rate-limits-)
lists the account-history endpoints (`Ledgers`, `TradesHistory`,
`ClosedOrders`) as costing **+4** per request rather than +2, with max counter
20 for both "Standard" (−0.5/sec) and "Higher Limits" (−1/sec) account levels.
The two official sources disagree on the history-call cost. This client
therefore paces history calls conservatively (treat them as the expensive
case) and callers should space out `Ledgers`/`TradesHistory` polling — a
handful of calls per minute is comfortably inside either accounting.

Practical guidance for this connector: poll `Balance`/`OpenOrders` at most
every few seconds, history endpoints much less often, and back off on
`EAPI:Rate limit exceeded` rather than retrying immediately.

## Key-handling rules for this project

- Keys live only in a local `.env` (see `.env.example`), which is git-ignored
  and must never be committed, pasted into chat, or sent anywhere.
- Create the key in Kraken account settings with **only** Query Funds,
  Query Ledger, and Query Orders & Trades enabled — no deposit, withdraw, or
  order permissions.
- The private key is shown once at creation; store it directly into `.env`.
