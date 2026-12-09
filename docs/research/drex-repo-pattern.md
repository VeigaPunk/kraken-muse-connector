# Foundation: the drex repo pattern

This connector is modeled directly on Joao's own **drex** repo —
https://github.com/VeigaPunk/drex — specifically its contract
(`docs/CONTRACT.md` in that repo, read 2026-12-08). Not a generic pattern:
the same shapes, applied to Kraken.

## How drex connects its app

drex is a self-hostable API service that aggregates one owner's Pix history
into a single SQLite file:

```
bank / PSP / aggregator / phone share-sheet
        │  (ingest token, per account)
        ▼
  DREX server (Bun, TypeScript, bun:sqlite)
  adapters → normalize + dedupe on endToEndId → drex.db
        │  read: /v1/pix · /v1/log · /v1/summary · /v1/export
        ▲ owner token            ▲ read-only token
   Android app                agent / scripts
```

The load-bearing ideas:

1. **Contract first.** `docs/CONTRACT.md` is the single source of truth
   shared by server and app: "Change it here first; both sides follow."
2. **A broker server holds all the power.** Sources and the app never talk
   to each other; everything flows through the server, which normalizes
   and dedupes on the `endToEndId` the Pix arrangement itself assigned.
3. **Scoped bearer tokens, least privilege per client.**
   `drx_owner_` (everything), `drx_read_` (every GET, nothing else —
   explicitly the *agent export* scope), `drx_ingest_` (push into exactly
   one account). Tokens are shown once and stored as SHA-256 hashes.
4. **Append-only history.** Entries are never edited; removal exists,
   rewriting does not.

## The 1:1 mapping to this connector

| drex | kraken-muse-connector |
|---|---|
| DREX server (broker) | `src/kraken_client.py` — the local broker process |
| PSP / bank sources behind the server | `api.kraken.com` behind the broker |
| Server-side secrets (ingest plumbing) | `KRAKEN_API_KEY` / `KRAKEN_API_SECRET` in a local `.env`, never committed, never shipped to a client |
| `drx_read_` token (agent, GET-only) | Kraken API key restricted to Query Funds / Query Orders & Trades / Query Ledger — read-only by the *provider's* permission scope, not by our promise |
| Android app / agent as read clients | Muse as the read client of the broker |
| `docs/CONTRACT.md` as source of truth | `docs/research/kraken-api-signing.md` + this doc: change the contract first, then the code |
| Append-only, dedupe on the system's own id | Ledger/trade reads keyed by Kraken's own ids (ledger id, txid); the broker never mutates account state — it has no methods that could |

## Why the broker is not optional here

drex's server exists because Pix sources can't be trusted to speak one
language to an app. Kraken forces the same shape for a harder reason:
every private request must be HMAC-SHA512-signed with a secret that
cannot be embedded in any client (and cannot be used by Muse's hosted
connectors, which only present static credentials). So the signing —
and the secret — live in exactly one place: the local broker. Clients
(Muse) ask the broker; the broker signs; Kraken only ever sees the
signature.

## Background reference

The wider BCB API Pix research (OAuth 2.0 + mTLS, cobrança, webhooks)
that informed the first draft lives in
[drex-pix-api.md](drex-pix-api.md) and
[pix-app-integration-patterns.md](pix-app-integration-patterns.md).
It is context, not the foundation — the foundation is the drex repo
above.
