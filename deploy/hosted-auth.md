# Hosted Taskwell sign-in on Beelink

The [public preview](https://taskwell.safebox.dev) offers an optional sign-in.
The garden exercise still uses simulated credits. Signing in creates a private
Taskwell session and opens a greeting at `/account`. Refreshing resets the
exercise. Enable funded assignments separately with the balance service.
The hosted app has no access to a connected wallet or the local Mac harness.

## Keycloak client

Keep Keycloak at `https://keycloak.safebox.dev/realms/oakgate`. Preserve the
existing realm, users, identity providers, flows and OakGate client. Register
a separate confidential OpenID Connect client with these settings.

| Setting | Value |
| --- | --- |
| Client ID | `taskwell-web` |
| Root and home | `https://taskwell.safebox.dev/` |
| Only valid redirect | `https://taskwell.safebox.dev/auth/callback` |
| Authentication | Client secret, standard authorization code flow, PKCE S256 |
| ID token signing | RS256 |
| Default client scopes | basic, profile |
| Disable | Direct grants, implicit flow, service accounts, device flow, full scope, refresh tokens |

Use a dedicated secret. Never give the app Keycloak administrator credentials
or OakGate secrets. Taskwell identifies people by verified issuer and subject.
The display name is for the greeting only. No Taskwell login grants wallet
permissions or provisions a wallet.

## Start and check

The original static Docker image remains the default. For authentication,
set these values in the deployment's owner-only, git-ignored `.env`. Supply
the actual Taskwell client secret privately on Beelink.

```dotenv
TASKWELL_BIND_ADDRESS=100.70.55.66
TASKWELL_PORT=8805
COMPOSE_FILE=compose.yaml:compose.auth.yaml
TASKWELL_CLIENT_SECRET=<dedicated secret>
```

```sh
chmod 600 .env
./start-taskwell.sh
docker compose ps
curl -fsS https://taskwell.safebox.dev/health
```

Keep TLS termination at the existing proxy with the original Host header.
Keep access logging disabled for callback URLs and avoid logging query strings,
cookies and credentials. Do not print the resolved Compose environment.

Open a private browser, choose **Sign in** and check the greeting. Verify
that another browser cannot open `/account` before signing in. **Sign out of
Taskwell** deletes only that local session. The shared Keycloak session can
sign you in again. This pilot has no back-channel logout. Local sessions
last up to 30 minutes from login even if the identity-provider session ends.

The private Redis service has no host port or disk persistence. Login state,
nonce and verifier expire after five minutes. The application discards the
tokens after validation. Restarting Redis ends Taskwell sessions and pending
logins. Redis contains no assignment or payment state.

## Tests and rollback

From `hosted/` use Poetry 1.8 with the export plugin, independently of the
local harness environment.

```sh
POETRY_VIRTUALENVS_IN_PROJECT=true poetry install --no-root
poetry run python -m unittest -v
poetry export -f requirements.txt -o requirements.txt
```

Export after dependency changes. The Docker build checks package hashes.
To restore the static preview, remove the Compose override and client secret
from the Taskwell environment after securing a private backup, then run
`docker compose -f compose.yaml up -d --build --wait --remove-orphans app`
in the dedicated Taskwell project. This removes Taskwell's private Redis
container. Disable only `taskwell-web` if retiring the integration. Leave
OakGate, its database and its clients running.

## Upgrading a previously paired deployment

The hosted image omits Acorn Connect, its QR scanner and the record
library. Compose no longer passes pairing flags, the application secret
or the binding key into the app. Old flags cannot reactivate those routes.
Keep the existing configuration and binding key in protected storage
if future reconnection is desired. Keep the balance encryption key and
database unchanged.

Rebuilding Taskwell leaves existing grants and records in place. It sends
no disconnect, revocation or deletion requests. Users can still manage
existing grants in OakGate. After upgrading, check that signed-in users
can open Work Assignments and that `/connect-acorn` and `/library` return
404. The Keycloak client and realm stay the same.

## Hosted working balances (Phase 5A)

This optional single-host pilot lets a signed-in user store Clear bearer
tokens for later use. The hosted demo still uses simulated funds. Phase 5A on its own enables neither paid inference nor wallet access. The operator controls the
encryption key and can access funds. Use dedicated test tokens only.

### First installation

1. Create a private persistent directory on local disk outside the repo.
   For the container's UID and GID use
   `sudo install -d -o 10001 -g 10001 -m 0700 /var/lib/taskwell-balances`.
2. Set these values in the existing private deployment environment.
   Generate a dedicated key with `openssl rand -hex 32` and back it up
   securely, separate from the database. Keep all current auth settings.
   The additional Compose file enables the feature.

   ```dotenv
   COMPOSE_FILE=compose.yaml:compose.auth.yaml:compose.balances.yaml
   TASKWELL_BALANCE_DIR=/var/lib/taskwell-balances
   TASKWELL_BALANCE_KEY=<64 lowercase hex characters>
   ```

3. Validate and build. Run initialization only on a new empty installation.
   The initializer refuses to overwrite a file. Startup requires an existing
   database and the matching key.

   ```sh
   docker compose config --quiet
   docker compose build app
   docker compose run --rm --no-deps app python vault.py init
   ./start-taskwell.sh
   ```

4. Check `/health`, sign-in and sign-out. Guests should be redirected from
   `/balances` and receive 401 on `/balances/data`. Sign in and compare
   credit and model views. Check a second account for isolation. Avoid
   logging request or response bodies at any proxy. Keep TLS, no caching
   and no proxy retries. Use only a trusted private link to the container.

For later upgrades run the usual start script without initialization.
To disable, remove the balances overlay from `COMPOSE_FILE` and restart.
Preserve both database and key. Users need the service enabled to withdraw.

### Custody and recovery

The SQLite database contains AES-GCM encrypted token collections bound to
a keyed index of verified issuer, subject and credit identity. Redis holds
sessions only. A transaction serializes each change and checks the balance
version. A keyed proof index blocks duplicate deposits across accounts,
including after a withdrawal. Redeem the original token and issue a fresh
one before funding again. Limits per identity are 100 tokens and 1,000
credits. Tokens must be unconditional cashuB envelopes up to 8,192 characters
for a pinned identity in hosted/credits.py. Keep existing identities in the
registry even after offers disappear.

Pasting a token uses an offline format and identity check. It neither authenticates
mint signatures nor detects externally spent proofs. Available is stored
face value. Pending is a cash-out awaiting acknowledgement. Spent tracks settled assignment calls. A cash-out removes the oldest token
from available before returning it. If interrupted, reopen **Show pending
token** and check OakGate before attempting redemption again. Confirmation
removes Taskwell's recoverable copy. Investigate failed redemptions before
confirming. No automatic retry, swap, consolidation or reversal occurs.

Back up with SQLite's online backup API or stop the app and take a consistent
copy. Protect old copies as bearer funds. Rehearse restore with the matching
key in isolation. A stale snapshot can omit deposits and resurrect withdrawn
tokens. Reconcile against holder records and mint state before reopening.
Never run two independent copies with the same funds.

Discovery compares Clear402's public chat models and terms on each refresh.
Only matching, approved Clear identities appear. Discovery sends no account, tokens or amounts. An outage leaves deposits and cash-out independent.
Use the hosted Poetry environment for offline tests with synthetic funds.

```sh
cd hosted
poetry install --no-root
poetry run python -m unittest -q
```

## Change refresh

For new purchases with change, Taskwell checks the selected credit
identity, zero fee, amount limit, refresh path and recovery window at
`https://compute.safebox.dev/info` before sending payment. Allow HTTPS to
that host for `POST /v1/funding/refresh`. This is independent of the QR
funding switch and its private connection. Clear402 sees the replacement
token as well as the original change. Treat both as bearer secrets.

Resume an interrupted refresh with the saved token and retry key. Keep
direct mint access available for old purchases with no saved gateway
route. In-flight gateway payments retain their saved route, even if
discovery changes. New refreshes never fall back to the mint. Exact
payments skip the refresh. No database migration is needed.

## Clear402 Funding Gateway

Set `TASKWELL_FUNDING_GATEWAY=true` on the hosted balances service to
route new QR requests for all six approved credits through Clear402.
Match exactly one entry in `funding_credits` by mint, unit and full keyset.
Only Inference Credits can use the older `funding` field when the list is
absent. Missing or ambiguous offers stop new payments. Verify the configured
receiver for each mint and the Spurline relay before enabling the gateway.
Taskwell checks both the offer and the NUT-18 recipient before displaying a QR.
The default is false. The existing encrypted vault and QR journal are reused.
Back up the vault and its key before rollout. No balance migration is required.

* On Beelink the app container must reach the same host's private Clear402
  listener at `http://100.70.55.66:3341`. This sends bearer secrets over
  local HTTP. Keep traffic on this trusted host and restrict the listener.
  Do not use this private HTTP connection across an untrusted network.
  Check both the private and public HTTPS gateway offers before rollout.
* Keep `TASKWELL_FUNDING_RELAY` and the service key in place until all
  existing direct requests finish. New requests use the gateway even
  when the relay remains configured. A fresh gateway-only installation
  can omit the relay and identity.
* Recreate the hosted app. Check a small deposit on each mint. Confirm
  only the selected credit balance increases and a paid assignment
  returns the expected change. Paste deposits and cash-out are unchanged.

### Recovering a gateway top-up

The gateway handles the mint and relay. Taskwell journals private creation,
status and claim credentials before use. Only the QR image, local reference,
amounts and progress reach the browser. A paid request waits for an active
assignment or cash-out to finish. Compatible tokens that fit one 8,192-character
envelope are reserved before a combined claim. Larger collections stay in
place and the new deposit is claimed separately. A deposit over the balance
or token-count limit waits for room in encrypted storage.

Check `SELECT state, COUNT(*) FROM qr_funding GROUP BY state;` for requests.
Keep the worker running. After a timeout it retries the same saved request.
Investigate prolonged `gw_claim` promptly within the mint's 24-hour recovery
window. On `review`, preserve both Taskwell and Clear402 journals and reconcile
by reference. Never retry with a new key, free reserved funds manually or ask
for a second payment. Completed deposits discard the local claim credentials.

To stop new gateway requests, set the flag to false with direct QR enabled.
Already journaled gateway jobs continue on their original route. Disabling
both QR options pauses all workers. Drain jobs before disabling either
receiver or rolling back to an older image.

## Direct QR funding

The optional receiver uses Taskwell's own Mainstay service key and a
single worker. It requires an existing balance vault and no Clear402
configuration. Keycloak authenticates the person requesting the deposit.
The QR contains a single-use NUT-18 request with a random reference and
an nprofile for the Taskwell service on `wss://spurline.safebox.dev`.
It contains no account identifier or spendable token. Anyone with the QR
can pay it. Confirm the destination, denomination and amount in OakGate.

### Provisioning

1. Keep `TASKWELL_FUNDING_RELAY` empty. Check for pending work, back up
   the current SQLite vault and preserve its encryption key. Build the
   hosted image with the authentication and balances overlays enabled.
2. Run `docker compose run --rm --no-deps app python identity.py init`
   **once** against the existing vault. It creates a mode-0600
   `service.nsec` beside the database and pins the npub in a separate
   table. Never reinitialize the vault. Protect a backup of the service
   key separately. Restore the same file on migration. Missing or changed
   keys for a bound vault stop startup. Inspect the public identity with
   `docker compose run --rm --no-deps app python identity.py info`.
3. Ensure OakGate permits the Spurline relay. Set
   `TASKWELL_FUNDING_RELAY=wss://spurline.safebox.dev` in the private
   environment and recreate the app. This adds the `qr_funding` table
   and its unique active-request index. Verify the npub and FIPS address
   at `/info`. The service is uncommissioned. No operator attestation is
   implied. Check the public identity before accepting funds.
4. Keep one app process. The worker queries the relay only for outstanding
   requests. A QR is displayed for five minutes with two additional minutes
   for delivery. The time limit is local. Never pay a saved or expired QR.
   Only one payment is credited per reference. Late or additional payments
   need operator reconciliation. Do not retry a payment blindly.

### Recovery

The worker verifies the encrypted NIP-17 message and matches the request,
mint, keyset, unit and exact amount. Only a configured zero-fee Clear mint
with refresh enabled can be used. The encrypted journal records the token
and mint retry key before exchange. A lost response retries the identical
request within the mint's 24-hour recovery window. Keep the worker online.
An unresolved refresh moves to review before the window closes. Investigate
promptly and preserve the journal. Do not regenerate a retry key.

A refreshed token waits in encrypted storage during an assignment, pending
cash-out or capacity conflict. Once there is space, the worker updates the
balance, proof index and receipt atomically. A completed request retains
its reference and encrypted amount without an extra token copy. Check
`SELECT state, COUNT(*) FROM qr_funding GROUP BY state;` before maintenance.
Drain outstanding requests before disabling the relay or rolling back.
Retain the database, service key and balance key. Clearing the relay setting
pauses direct collection while leaving paste funding available.

## Hosted funded assignments (Phase 5B)

This single-host pilot uses the existing Phase 5A database, encryption key,
session checks and Compose files. The default is off. No schema change,
Keycloak change or new Redis data is needed. Never reinitialize
an existing vault. Back up and rehearse recovery of the current vault before
enabling payments. Keep the same host directory and key.

1. Build and check the hosted image with assignments off. Verify existing
   balances, sign-in and any pending cash-outs.
2. Set `TASKWELL_ASSIGNMENTS=true` in the private deployment environment.
   Run `docker compose config --quiet` followed by
   `docker compose up -d --no-deps --build --wait app`.
3. Check guest denial on the balance endpoints, the authenticated rates and
   the assignment confirmation. Opening the form costs nothing. A funded
   smoke test requires separate spending approval.

The hosted worker uses a bounded Python step queue and an embedded copy of
the pinned Clear402 client. The local LangGraph harness and local journals
remain separate. The encrypted balance contains the selected assignment,
next prompt, reserved token and SDK journal. A per-balance OS lock excludes
concurrent workers. Run on a local filesystem with SQLite and flock support.
Four threads can work on separate balances. A busy service rejects new work.
The worker never holds a SQLite write transaction during a network call.

Each fresh step checks terms and the unpaid 402 challenge. A balance with
an assignment blocks new deposits and cash-outs until resolution. Settlement
records the charge, change and next step together. The last ten reports
per credit include prompts and answers. They are visible to the signed-in
holder and readable by the server operator with the key. Taskwell stores reports in the same encrypted vault.

### Interrupted purchases and rollback

- Closing a tab or signing out does not cancel an approved run. After
  restart, the user explicitly resumes the same job. No startup spending.
- A preflight failure stops work before the next token is submitted.
  Previously settled charges and drafts remain. The unused token is released.
- For a pending purchase, resume with the original request and idempotency
  key, settlement ticket or mint refresh key. Resume promptly within the
  mint recovery window. An already settled SDK result can be accounted
  locally without another paid request.
- Unexpected settlement, proof reuse or expired refresh requires manual
  reconciliation. Preserve the encrypted state and matching key. Never
  reset a pending payment, disclose tokens in logs or replay a backup
  against a live service.
- Drain workers before maintenance. To disable new execution set the flag
  to false and recreate only the app on this revision. Reserved tokens
  remain locked. Re-enable this version to resume. Avoid downgrading to
  Phase 5A while any assignment exists, since that code has no job guard.


## Additional comparison gateways

With the balances overlay active, optionally set this variable in the
deployment environment. Replace these examples with trusted Clear402
origins reachable from the Taskwell container.

```dotenv
TASKWELL_DISCOVERY_ORIGINS=https://alpha.example,https://beta.example:8443
```

Leave it empty for the primary gateway alone. The hosted app adds up to
four unique HTTPS origins to the primary, ignoring duplicates and warning
about invalid or excess entries. Use bare origins without credentials,
paths, queries or fragments. Use only endpoints whose public rates and
hostnames can be shown to every signed-in user. Run the usual Compose
refresh without reinitializing the vault.

Open **Compare rates** and refresh. Each additional gateway receives
only public GETs for `/v1/models` and `/api/terms`. Taskwell compares them
against each other and the installed credit identities. Missing or stale
terms, unsupported assets and unrecognized credits yield no matching
offer. A failed gateway is flagged separately. The authenticated
`/balances/comparisons` endpoint accepts no user-selected destinations.
Removing the setting and recreating the app turns off extra discovery.
Neither enabling nor disabling comparisons changes payment policy,
balances, assignment history or recovery.

## Cancelling a pending Clear payment

Deploy Clear402 with the cancellation endpoint first. Hosted Taskwell
can request cancellation for a pending single Clear token before
settlement on a change-enabled route. Exact payments bind the receipt to
the route, mint, unit, keyset and price. Overpayments retain their original
change quote. Both use the original gateway, policy, retry key and
token under the same worker lock as Resume. A matching zero-charge
receipt allows one atomic balance release with a cancelled report.
A lost reply leaves the reservation in place. Repeat cancellation to
obtain the same receipt. If the gateway already accepted the payment,
resume its original settlement. Never unlock or edit the vault manually.

Pending settlement tickets, change refresh and operations
requiring review retain their existing recovery procedures. A provider
availability message never grants permission to spend again.
