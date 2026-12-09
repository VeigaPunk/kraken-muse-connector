# How Apps Actually Connect to the Pix API — and the Pattern Our Kraken Integration Mirrors

> Foundational architecture doc for `kraken-muse-connector`. The Pix ecosystem is the
> reference design: a high-value, secret-bearing, request-signing payment API that
> **no production app calls directly**. This document describes the pattern the whole
> ecosystem converged on, then maps it 1:1 onto our Kraken integration.
> Companion research: [`drex-pix-api.md`](./drex-pix-api.md). Researched 2026-12-08;
> Pix-side claims cite the same sources.

## 1. The non-negotiable constraint

A Pix integration must present, on every call:

1. an **OAuth 2.0 client secret** (client-credentials grant), and
2. an **mTLS client certificate + private key**, with the access token cryptographically
   bound to that certificate's thumbprint (RFC 8705 proof-of-possession)
   ([docs.cielo.com.br — Requisitos de segurança](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca);
   [developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix)).

Both are long-lived master secrets. A mobile app binary is public: anything embedded in
it can be extracted (decompilation, proxying, rooted devices). Therefore **the secrets
can never live in the app**, and — since the mTLS handshake itself must originate from
the secret holder — the API calls can't either. This isn't a style preference; it's
forced by the auth model. Kraken's API has the same shape (see §5): an API key plus a
private key that must *sign every request* (HMAC-SHA512 over nonce + payload). A signer
is a secret-holder, so the same constraint applies.

## 2. The canonical architecture: app → backend broker → PSP API

```
┌────────────┐   (1) app session auth    ┌──────────────────────┐  OAuth2 + mTLS  ┌─────────┐
│ Mobile /   │ ────────────────────────▶ │  Backend broker      │ ──────────────▶ │ PSP API │
│ web app    │ ◀──────────────────────── │  (integrator's       │ ◀────────────── │ (API    │
└────────────┘   (4) state via API/      │   server)            │   webhook POST  │  Pix)   │
                  push from broker       │                      │                 └─────────┘
                                         │  holds: client_id,   │
                                         │  client_secret, mTLS │
                                         │  cert + private key  │
                                         └──────────────────────┘
```

- **The app** authenticates to *the integrator's own backend* with ordinary app
  credentials (user login/session). It asks the backend for business operations:
  "create a charge for order 123", "show me the QR", "is order 123 paid?"
- **The backend broker** is the only component that holds PSP credentials. It fetches
  and caches the OAuth token, opens the mTLS connection, calls the API Pix, stores
  `txid` ↔ order mappings, and returns to the app only what the app may see: the
  `pixCopiaECola` string / QR image, charge status, amounts.
- **The payer's own banking app** is a separate actor: it scans the BR Code, fetches the
  dynamic payload from the PSP's `location` URL, and the user approves payment *there* —
  the merchant app never touches payer credentials
  ([fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB](https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/)).

This is not theoretical: PSPs productize exactly this split. Sicredi documents an
"approved provider" (*provedor homologado*) path where the provider holds the
certificate and the merchant integrates only with the provider
([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix));
aggregators (Efí, Mercado Pago, OpenPix…) wrap the same BCB spec behind their own
backend APIs ([boldrails.com/payments/brazil](https://boldrails.com/payments/brazil);
[transfero.com/blog/pix-api](https://transfero.com/blog/pix-api)). Even BCB's own flow
description for QR initiation has the payer app talking to *its PSP's backend*, which
generates the payment order
([fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB](https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/)).

## 3. Token flow (backend side)

1. Broker opens an mTLS connection to the PSP token endpoint presenting its client
   certificate.
2. `POST /oauth/token` with `Authorization: Basic base64(client_id:client_secret)`,
   `grant_type=client_credentials`, and the **least scopes the broker needs**
   (`cob.write cob.read webhook.write …`)
   ([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix)).
3. Broker caches the Bearer token until shortly before `expires_in` (read from the
   response, never hard-coded), then refreshes. The token is useless if stolen without
   the certificate, because the resource server verifies the cert thumbprint matches
   the token's binding
   ([docs.cielo.com.br](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)).
4. API calls go out over mTLS with `Authorization: Bearer <token>`. The app never sees
   the token, the secret, or the certificate — it can't leak what it never had.

Design rules the pattern implies, which we adopt verbatim:

- **One credential holder.** Exactly one component can sign/authenticate. Everything
  else is a client of that component.
- **Least-scope credentials.** The broker's PSP credentials are scoped per resource;
  a read-only integration gets read-only scopes (`cob.read`, `pix.read`) and *cannot*
  refund or charge, even if the broker is compromised.
- **Secrets in a vault, not in code or config files in the repo.** PSP onboarding hands
  you a private key file and a secret; both belong in managed secret storage with
  rotation, and audit logs are kept (Cielo, e.g., keeps API access audit logs ≥ 1 year
  [docs.cielo.com.br](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)).

## 4. State updates: webhooks first, polling as reconciliation

Pix settles in seconds, but the *merchant system* learns about it asynchronously:

- **Primary: webhooks.** The broker registers a webhook URL per Pix key
  (`PUT /webhook/{chave}`); the PSP POSTs `{"pix":[…]}` on settlement
  ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/)). The broker verifies
  the callback (mTLS channel recommended by BCB
  [docs.cielo.com.br](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)),
  settles **idempotently on `endToEndId`**, updates its own state, and only then
  notifies the app (push / app polls the *broker*, never the PSP).
- **Webhook ≠ truth.** Before fulfilling, the broker confirms with
  `GET /cob/{txid}` / `GET /pix/{e2eid}` — "receive through webhooks, confirm through
  the API" ([skillmd.com — Brazil payment rails](https://skillmd.com/skills/felipealvarenga/brazil-payment-rails)).
- **Fallback: polling/reconciliation.** Webhooks can be missed (endpoint down,
  retries exhausted). Robust brokers also poll `GET /pix?inicio&fim` /
  `GET /cob?...` on a schedule and reconcile against local state — the same endpoints
  serve both the "did it arrive?" check and end-of-day reconciliation
  ([transfero.com/blog/pix-api](https://transfero.com/blog/pix-api)).
- **Idempotency is designed in, not bolted on.** Charges are created with
  client-chosen `txid` via PUT and refunds with client-chosen `id` via PUT, so a
  retried request after a lost response lands on the same resource instead of
  duplicating money movement
  ([ronutz.com — HTTP Methods](https://ronutz.com/en/learn/http-methods-the-verbs/)).

## 5. The mirror: our Kraken integration

Kraken's private REST API is the same architectural animal as the API Pix:

| Pix API | Kraken API |
|---|---|
| OAuth client_id + client_secret | API key (public identifier) |
| mTLS private key signs the channel; token bound to cert | API private key **signs every request** (HMAC-SHA512 over nonce + POST data, base64) — **[Kraken signing details from Kraken's public API documentation as generally published; not re-fetched in this research pass — verify against docs.kraken.com before implementing]** |
| Per-resource OAuth scopes (`cob.read`…) | Per-key permission checkboxes (Query Funds, Query Orders, Withdraw…) — grant only the read boxes |
| PSP hosts the API; BCB sets the spec | Kraken hosts the API |
| App → broker → PSP | **Muse / agent → local broker → Kraken** |

Concretely, this is why the Kraken connector is a **local broker**, not a Muse cloud
connector: Muse's connector egress can attach a static key header but cannot compute a
fresh HMAC signature per request — exactly as a phone app cannot present an mTLS
private key. The component that holds the private key and signs must be a process we
control end-to-end. So:

```
Muse (agent) ──calls──▶ local broker (user's machine/VM)
                            · holds Kraken API key + private key in secure storage
                            · builds nonce, signs each request (HMAC-SHA512)
                            · exposes a narrow, read-only tool surface to the agent
                            · polls Kraken REST for state (Kraken's private API has no
                              webhooks for account data; polling *is* the reconciliation
                              loop, cf. §4 fallback)
                         ──signed HTTPS──▶ api.kraken.com
```

Rules carried over from the Pix pattern:

1. **Keys never leave the broker.** The agent receives balances, orders, and ledger
   data — never key material. Keys are created by the user in Kraken's UI with
   **read-only permissions** (Query Funds / Query Ledger / Query Orders & Trades),
   mirroring least-scope OAuth grants.
2. **The broker is the only signer.** If it isn't signed by the broker, it doesn't go
   to Kraken — same as "if it isn't over the broker's mTLS channel, it doesn't reach
   the PSP."
3. **Polling with reconciliation semantics.** Kraken state (balances, open orders,
   fills) is pulled on demand/schedule and diffed against the last snapshot — the
   `GET /pix` reconciliation pattern, minus webhooks.
4. **Idempotency & nonces.** Kraken's nonce requirement is the analogue of Pix's
   PUT-with-client-id: it makes requests uniquely ordered and replay-resistant; the
   broker owns nonce discipline.
5. **Sandbox first.** Pix integrations certify in the PSP's homologation environment
   before production keys are cut; for Kraken, the equivalent discipline is: build and
   test against read-only keys and public endpoints first, and treat any future
   write/trading permission as a separate, explicitly-scoped credential — never an
   upgrade of the read-only key in place.

## 6. Anti-patterns this doc exists to prevent

- ❌ Embedding PSP client secrets / mTLS keys — or Kraken private keys — in an app, a
  repo, a chat message, or a cloud connector that can't sign.
- ❌ Letting the client poll the upstream API directly "for freshness" (it can't
  authenticate anyway; and it bypasses idempotency/reconciliation).
- ❌ Treating a webhook (or a single poll) as final truth without a confirmatory read.
- ❌ One omnibus credential: read, write, and withdraw under a single key. Pix scopes
  and Kraken key permissions both exist precisely to split these.

## Sources

- BCB API Pix spec + rendered OpenAPI — https://github.com/bacen/pix-api ·
  https://bacen.github.io/pix-api/
- BCB, *Manual de Padrões para Iniciação do Pix* (mirror) —
  https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/
- Sicredi, *API Pix getting started* —
  https://developers.sicredi.com.br/public/docs/getting-started-pix
- Cielo, *Requisitos de segurança* —
  https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca
- Transfero, *Pix API integration guide* — https://transfero.com/blog/pix-api
- Brazil payment rails (webhook/idempotency practice) —
  https://skillmd.com/skills/felipealvarenga/brazil-payment-rails
- Ronutz, *HTTP Methods* (Pix PUT idempotency) —
  https://ronutz.com/en/learn/http-methods-the-verbs/
- Boldrails, *Payments in Brazil* (aggregator/broker market structure) —
  https://boldrails.com/payments/brazil

Kraken-side signing specifics are flagged inline as not re-verified in this pass and
must be confirmed against Kraken's official API documentation during implementation.
