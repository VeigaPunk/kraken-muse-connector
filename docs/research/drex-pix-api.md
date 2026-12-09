# The BCB Pix API (API Pix) — Research Foundation

> Purpose: foundational reference for the `kraken-muse-connector` project. The Pix API is
> the model integration we mirror: a regulated payment API that **no client app talks to
> directly** — every real integration puts a credential-holding backend between the app
> and the API. Researched 2026-12-08. Every major claim is cited inline; anything not
> verified against a source actually opened is marked **[unverified]**.

## 1. What the API Pix is — and is not

Pix is Brazil's instant-payment arrangement, created and regulated by the Banco Central
do Brasil (BCB). The **API Pix** is BCB's standardized REST API that a receiving user's
*payment service provider* (PSP — their bank or payment institution) exposes so the
receiving user can automate charges, track received payments, and issue refunds.

- The BCB publishes the functional specification as a single OpenAPI 3.0 document
  (`openapi.yaml`) in its own GitHub repository; the repo README states it "defines the
  functional specifications in OpenAPI 3.0 format for the API Pix" and that security
  aspects are **out of scope for the repo** — they live in two BCB manuals, the *Manual
  de Padrões para Iniciação do Pix* and the *Manual de Segurança do Pix*
  ([github.com/bacen/pix-api](https://github.com/bacen/pix-api)).
- Current release at time of research: **2.11.0-rc1**; a rendered view of `master` is
  published at [bacen.github.io/pix-api](https://bacen.github.io/pix-api/)
  ([github.com/bacen/pix-api](https://github.com/bacen/pix-api)).
- **The BCB does not operate the API for end users.** Each PSP implements the spec,
  hosts its own base URL, issues credentials, and connects the client to the Pix
  arrangement: "The BCB does not run the API for companies. Your bank or payment
  institution implements it, issues your credentials and connects your system to Pix"
  ([transfero.com/blog/pix-api](https://transfero.com/blog/pix-api)). The rendered spec
  says the same from the other side: "A API Pix padroniza serviços oferecidos pelo PSP
  recebedor" — the API standardizes services offered by the *receiving PSP*
  ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/)).
- Versioning follows SemVer, and the major version appears in the URL path (`/v2/...`);
  clients must tolerate additive changes (new optional fields, new enum values) without
  breaking ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/)).
- Errors follow **RFC 7807** problem-details, with `type` URIs of the form
  `https://pix.bcb.gov.br/api/v2/error/<TipoErro>`; 2xx = success, 4xx = client/state
  errors, 5xx = PSP-side problems
  ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/)).

> **Naming note for this project:** Joao's "drex" app is a Pix-history app (Pix records
> keyed by `endToEndId` in a local SQLite file). It is *not* connected to BCB's Drex
> CBDC platform; "the drex Pix API" in our docs always means the API Pix specified here.

## 2. Authentication and authorization model

Two independent layers, both mandatory in production:

### 2.1 OAuth 2.0 client-credentials grant

- The PSP must implement the **OAuth 2.0 framework (RFC 6749) with mutual TLS (mTLS,
  RFC 8705)** for API authentication, per the *Manual de Padrões para Iniciação do Pix*
  (quoted in [fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB](https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/)).
- The flow is **client credentials**: the client POSTs to the PSP's token endpoint with
  `Authorization: Basic base64(client_id:client_secret)`, `grant_type=client_credentials`
  and a space-separated `scope` list, and receives a Bearer access token whose lifetime
  is returned in `expires_in` (read it, don't hard-code it)
  ([developers.sicredi.com.br — API Pix getting started](https://developers.sicredi.com.br/public/docs/getting-started-pix)).
- **Scopes are per-resource**, e.g. `cob.write`, `cob.read`, `webhook.read`,
  `webhook.write` in Sicredi's production example
  ([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix));
  the BCB spec defines a scope per resource so different client profiles can be granted
  different capabilities ([transfero.com/blog/pix-api](https://transfero.com/blog/pix-api)).
- Each PSP runs **its own Authorization Server and Resource Server**, both implementing
  mTLS; the token is *certificate-bound* — the resource server checks that the
  certificate thumbprint bound to the access token matches the certificate presented on
  the TLS connection (proof of possession, RFC 8705 §3)
  ([docs.cielo.com.br — Requisitos de segurança](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)).
- The `client_id` is bound to the receiving user's CPF/CNPJ and can only access that
  holder's transactional accounts
  ([docs.cielo.com.br](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)).

### 2.2 Mutual TLS with client certificates

- Every connection must use TLS 1.2+ with forward-secrecy cipher suites; client
  certificates must come from a recognized CA or the PSP itself — **self-signed
  certificates are not accepted**
  ([docs.cielo.com.br](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)).
- Onboarding at a typical PSP: register in the developer portal, submit a CSR, get the
  signed certificate + private key, then generate the OAuth credentials; homologation
  (sandbox) environments follow the same routes with a different host
  ([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix)).
- **Sandbox ≠ production security:** at Cielo, mTLS is *not* required in sandbox but is
  **mandatory in production** for creating charges, refunds, and queries
  ([developercielo.github.io/manual/apipix](https://developercielo.github.io/manual/apipix)).

Why this matters architecturally: an OAuth client secret *and* an mTLS private key are
both long-lived, high-value secrets that must be presented from the integrating system.
Neither can ship inside a mobile app binary (extractable) — this is the root reason for
the broker architecture in `pix-app-integration-patterns.md`.

## 3. Core resources and endpoints

Paths below are relative to the PSP's API base (e.g. Sicredi production:
`https://api-pix.sicredi.com.br/api/v2`, token at `.../oauth/token`
([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix))).

### 3.1 Charges — immediate (`cob`)

| Operation | Endpoint | Notes |
|---|---|---|
| Create charge | `PUT /cob/{txid}` | Client chooses the `txid` (26–35 alphanumeric chars); PUT makes creation retry-safe |
| Create charge (PSP-assigned txid) | `POST /cob` | PSP generates the txid |
| Revise charge | `PATCH /cob/{txid}` | Increments the charge's `revisao` counter |
| Get charge | `GET /cob/{txid}` | |
| List charges | `GET /cob?inicio=…&fim=…` | Filter by period/status |

Endpoint semantics per the BCB spec as analyzed in
[ronutz.com — HTTP Methods](https://ronutz.com/en/learn/http-methods-the-verbs/) (which
quotes spec release 2.11.0-rc1 directly). A charge request carries `calendario`
(`expiracao` in seconds for immediate charges), `devedor` (payer name + CPF/CNPJ),
`valor.original`, the receiver's Pix `chave`, and optional `solicitacaoPagador` /
`infoAdicionais` ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/)).

**Charge lifecycle (status enum):** `ATIVA` → `CONCLUIDA` (paid; the charge then embeds
the settled `pix` object) or → `REMOVIDA_PELO_USUARIO_RECEBEDOR` /
`REMOVIDA_PELO_PSP`. **[Status enum values are from the OpenAPI spec's well-known schema;
the rendered spec pages opened for this research confirmed the lifecycle states
`expirada`/`vencida`/`concluida` for payload-serving purposes but the enum itself was
not re-read line-by-line — treat as high-confidence but not re-verified here.]**

### 3.2 Charges with due date (`cobv`) and batches

`PUT /cobv/{txid}`, `PATCH /cobv/{txid}`, `GET /cobv/{txid}`, `GET /cobv`, plus batch
management `PUT /lotecobv/{id}`, `PATCH /lotecobv/{id}`, `GET /lotecobv/{id}`,
`GET /lotecobv`. A `cobv` adds `calendario.dataDeVencimento`,
`calendario.validadeAposVencimento`, and `valor` components `juros` (interest), `multa`
(fine), `desconto` (discount), `abatimento` — it is the Pix equivalent of an invoice
([transfero.com/blog/pix-api](https://transfero.com/blog/pix-api);
[bacen.github.io/pix-api](https://bacen.github.io/pix-api/)).

### 3.3 Received Pix and refunds (devolução)

| Operation | Endpoint |
|---|---|
| List received Pix | `GET /pix?inicio=…&fim=…` (filterable by `txid`, `cpf`, `cnpj`) |
| Get one received Pix | `GET /pix/{e2eid}` |
| Request refund | `PUT /pix/{e2eid}/devolucao/{id}` — client-generated refund `id`, so retries cannot double-refund |
| Get refund | `GET /pix/{e2eid}/devolucao/{id}` |
| List refunds | `GET /pix/{e2eid}/devolucao` |

([ronutz.com](https://ronutz.com/en/learn/http-methods-the-verbs/) for the refund PUT
semantics; endpoint set corroborated by
[funcoding.ai — mcp-pix-bcb](https://funcoding.ai/en/mcp/codespar/mcp-dev-latam/packages-payments-pix-bcb/).)
Every settled Pix carries a scheme-wide **`endToEndId`** (32 chars, starts with `E`),
assigned at settlement; reconciliation and refunds key on `txid` + `endToEndId`, never
on payer name or amount ([skillmd.com — Brazil payment rails](https://skillmd.com/skills/felipealvarenga/brazil-payment-rails)).
Ordinary refunds (full or partial) can be executed against the original `endToEndId`;
fraud/operational-failure returns go through the **MED** (Mecanismo Especial de
Devolução), created by BCB Resolution No. 103 and updated by Resolution No. 493
([transfero.com/blog/pix-api](https://transfero.com/blog/pix-api)).

### 3.4 Payload locations (`loc`) — how a charge becomes a QR code

Creating a charge returns a **`location`**: a URL (under the PSP's `pix` host) from
which the charge's JSON payload can be fetched (`GET /{pixUrlAccessToken}`, and
`GET /cobv/{pixUrlAccessToken}` for due-date charges). The payer's banking app fetches
that payload when the QR is scanned, instead of trusting data embedded by the merchant
([bacen.github.io/pix-api](https://bacen.github.io/pix-api/) — CobPayload error section).
Recent spec versions also return the ready-made **`pixCopiaECola`** string on the charge
object itself (added in spec 2.6.0, per the repo changelog quoted at
[api.github.com/repos/bacen/pix-api](https://api.github.com/repos/bacen/pix-api/commits/d51b9d0209310313498b2e2650ce48a47f1ae279)).

### 3.5 Recurrence (Pix Automático) — newer surface

The current spec also standardizes recurring charges: `POST /rec`, `GET/PATCH
/rec/{idRec}`, `POST /solicrec`, `GET /solicrec/{idSolicRec}`, `GET/PATCH
/cobr/{txid}`, and their payload locations — all confirmed in the rendered spec's error
catalogue ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/)). Out of scope for
our connector, listed for completeness.

## 4. QR codes: BR Code and Pix copia-e-cola

- Both static and dynamic Pix QR codes follow the **BR Code** standard — the EMV
  Merchant-Presented Mode format (EMV-QRCPS) defined in BCB's *Manual do BR Code*; the
  Pix-specific rules are in §1 of the *Manual de Padrões para Iniciação do Pix*
  ([fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB](https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/)).
- A BR Code payload is EMV TLV: field `00` payload format, field `26` merchant account
  with GUI **`br.gov.bcb.pix`** (plus the Pix key for static codes, or the payload
  `location` URL for dynamic codes), field `53` currency `986` (BRL), field `58` country
  `BR`, field `62` the `txid`, terminated by field `63` with a **CRC16-CCITT (0x1021)**
  checksum ([devflier.com/work/br-code-pix](https://devflier.com/work/br-code-pix)).
- **Static QR**: built by the receiver's own software from key + optional amount + txid;
  reusable, payer can pay any amount any number of times
  ([fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB](https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/)).
- **Dynamic QR**: must be generated through the API Pix (a `cob`/`cobv`) — the payload
  carries the exact amount, expiry, and txid, and is fetched live from the `location`
  ([fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB](https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/)).
- **Pix copia-e-cola** is the same BR Code payload as a copyable string — used when the
  payer can't scan (e.g. paying on the same phone). The string *is* the payload; there
  is no separate format ([devflier.com/work/br-code-pix](https://devflier.com/work/br-code-pix)).

## 5. Webhooks — payment confirmation

- Webhooks are **registered per Pix key through the API itself**:
  `PUT /webhook/{chave}` (body: `{"webhookUrl": "https://…"}`), `GET /webhook/{chave}`,
  `DELETE /webhook/{chave}`, `GET /webhook`; parallel endpoints exist per resource
  family — `PUT/GET /webhookcobv`, `PUT/GET /webhookcob`, `PUT/GET /webhookrec`
  ([bacen.github.io/pix-api](https://bacen.github.io/pix-api/) — Webhook error sections).
- When a Pix settles against that key, the PSP **POSTs a JSON body `{"pix": [ … ]}`** —
  an array of settled Pix objects (each with `endToEndId`, `txid`, `valor`, `horario`,
  payer info, and any `devolucoes`) — to the registered URL. **[The `{"pix":[…]}` body
  shape is the long-standing spec behaviour and is corroborated by PSP docs and the
  reconciliation guidance at [skillmd.com](https://skillmd.com/skills/felipealvarenga/brazil-payment-rails)
  ("The PSP notifies a received Pix"); the exact JSON schema was not re-read from
  openapi.yaml in this pass.]**
- BCB *recommends* running the webhook channel over the same mTLS certificates used for
  the API, though different certificates are allowed by prior agreement between PSP and
  receiving user ([docs.cielo.com.br](https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca)).
- Webhooks are a *notification*, not the source of truth: the integrating system should
  confirm state via `GET /cob/{txid}` / `GET /pix/{e2eid}` before fulfilling, and treat
  `endToEndId` as the idempotency key when settling
  ([skillmd.com — Brazil payment rails](https://skillmd.com/skills/felipealvarenga/brazil-payment-rails)).

## 6. Environments and homologation

- There is **no BCB-run sandbox**. Each PSP provides its own homologation environment
  (same routes, different host — Sicredi: "a base de homologação não é pública", issued
  at onboarding; Cielo: sandbox credentials by request, mTLS waived)
  ([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix);
  [developercielo.github.io/manual/apipix](https://developercielo.github.io/manual/apipix)).
- Typical go-live sequence at a PSP: developer-portal registration → CSR/certificate
  issuance → OAuth credential generation → homologation tests → production certificate
  (mTLS enforced) → enablement
  ([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix);
  [developercielo.github.io/manual/apipix](https://developercielo.github.io/manual/apipix)).
- Some PSPs offer an alternative "approved provider" path where the provider's
  certificate and credentials are used and the merchant never integrates directly —
  i.e. the broker pattern, productized
  ([developers.sicredi.com.br](https://developers.sicredi.com.br/public/docs/getting-started-pix)).

## 7. Source list

Primary (opened for this research):
- BCB, *API Pix spec repo + rendered OpenAPI* — https://github.com/bacen/pix-api ·
  https://bacen.github.io/pix-api/
- BCB, *Manual de Padrões para Iniciação do Pix* v2.6.3 (mirror) —
  https://fliphtml5.com/mgaoj/djcf/PIX_Manual_BCB/
- Sicredi developer docs, *API Pix getting started* —
  https://developers.sicredi.com.br/public/docs/getting-started-pix
- Cielo developer docs, *API Pix manual* + *Requisitos de segurança* —
  https://developercielo.github.io/manual/apipix ·
  https://docs.cielo.com.br/pix-can-cbk/docs/requisitos-de-seguranca

Secondary (opened via search results):
- Transfero, *Pix API: How to Integrate Pix Into Your Platform* — https://transfero.com/blog/pix-api
- Ronutz, *HTTP Methods* (quotes API Pix 2.11.0-rc1) — https://ronutz.com/en/learn/http-methods-the-verbs/
- Brazil payment rails skill — https://skillmd.com/skills/felipealvarenga/brazil-payment-rails
- br_code_pix package study (BR Code TLV/CRC16 details) — https://devflier.com/work/br-code-pix

Not verified in this pass: the exact `openapi.yaml` line-level schemas for the cob
status enum and the webhook request body (marked inline above); BCB's own site
(bcb.gov.br) did not render extractable text when fetched, so manual citations go
through the mirror and the spec repo's own links to those manuals.
