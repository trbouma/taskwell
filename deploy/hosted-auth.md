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
Taskwell** ends only that Taskwell **User Session**. The shared Keycloak session can
sign you in again. This pilot has no back-channel logout. User Sessions
last up to 30 minutes from login even if the identity-provider session ends.

The private Redis service has no host port or disk persistence. Login state,
nonce and verifier expire after five minutes. The application discards the
tokens after validation. Restarting Redis ends Taskwell User Sessions and pending
logins. Redis contains no assignment or payment state.

### Inference Sessions survive sign-out

One signed-in account can manage multiple Clear402 Inference Sessions.
Taskwell matches a Credit Key by mint, unit and keyset before offering
to fund or top up a managed Inference Session. Keep the encrypted vault and
`TASKWELL_BALANCE_KEY` together across deployments. They protect access to
the managed Session API Keys, Recovery Keys and pending operations.

An external Session API Key is connected for the current tab. Never request
its Recovery Key. Disconnecting or ending a User Session leaves the provider
balance open. To recover an interrupted operation, sign back in with the same
account and resume the original operation. See the [session guide](../website/sessions.md).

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
can open My Taskwells and that `/connect-acorn` and `/library` return
404. The Keycloak client and realm stay the same.

## Hosted working balances (Phase 5A)

**Current deployment.** The account vault stores managed and remembered
Session API Keys and previous working balances. Enable hosted assignments
and metered assignments to offer new signed-in work through Inference Sessions.
Disabling them does not re-enable working-balance purchases.

Keep the existing database, directory, encryption key, authentication issuer
and recovery worker configuration. No migration or transfer is needed. Signed-in
accounts may only read history, delete completed reports, withdraw and confirm
previous tokens, check issued QR requests, resume pending deposits and resume
or cancel saved purchases. Test Drive uses its separate vault.

The Phase 5A payment descriptions below document the older journal and recovery
protocol. New signed-in funding goes through managed Inference Sessions.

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
including after a withdrawal. Use fresh tokens for each deposit. Each identity holds up to 100 tokens without a separate
aggregate credit limit. Per token or QR request, allow up to 100,000
Clear Brazil Inference Credits or 1,000 units of any other credit.
Check the gateway’s max_quote_amount and max_refresh_amount before
large payments. Combined claims remain limited to 1,000 credits. Taskwell accepts Bech32m (`cashub1`) and traditional `cashuB` tokens. Sharing defaults to Bech32m. The decoded token must be an unconditional cashuB envelope up to 8,192 characters
for a pinned identity in hosted/credits.py. Keep existing identities in the
registry even after offers disappear.

Pasting a Credit Key checks its format and identity locally on the server.
Only confirmation starts a swap. Hosted deposits require the pinned
Clear402 gateway’s zero-fee refresh offer even when QR funding is disabled.
Taskwell saves the encrypted input, retry key and deadline before sending
the token to the gateway. It credits only a validated, equal-value replacement.
An interrupted swap reserves a token slot while existing funds stay available.
Use **Resume deposit** within the advertised window (up to 24 hours).
Never issue a new retry key for a pending exchange, even if the input
appears spent. Preserve expired records for operator review. Resolve pending
deposits before downgrading to a release without deposit recovery.

Existing balances are not migrated. Their totals can include original tokens
that have since been spent outside Taskwell. Check these separately.

Pending is a cash-out awaiting acknowledgement. Spent tracks settled assignment calls. A cash-out removes the oldest token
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

Resume an interrupted refresh with the saved token, retry key and deadline.
Clear402 forwards that key unchanged to the same mint, including for older
checkpoints without a route marker. Unknown routes fail closed. Exact
payments skip refresh. No database migration is needed.

## Clear402 Funding Gateway

Set `TASKWELL_FUNDING_GATEWAY=true` on the hosted balances service to
finish previously issued QR requests through Clear402. The signed-in workspace
no longer creates working-balance QR requests.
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
* Follow the upgrade checks below for older relay installations.
  New installations can omit the service identity.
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

Drain outstanding QR jobs before disabling the gateway flag or rolling
back. Disabling it pauses the QR worker. Pasted tokens and assignment
change refresh work independently.

## Upgrading from direct QR funding

1. Pause new QR requests while keeping the previous worker running.
   Check the state counts above. A legacy `waiting` request names the
   old receiver. Let it settle or expire on the **previous image** with its
   original relay and key. The new QR worker refuses startup while such
   requests exist. Never replace a payable QR or edit its state manually.
2. Back up the vault and retain its encryption key, the previous image
   and any existing `service.nsec` separately. Preserve the bound service
   key with mode 0600. Taskwell still verifies the npub and publishes the
   same public identity at `/info`. The key no longer receives payments.
3. Keep `TASKWELL_FUNDING_GATEWAY=true`. The old `TASKWELL_FUNDING_RELAY`
   setting is unused. Taskwell needs neither a relay client nor direct mint
   access. Keep the gateway reachable until recovery completes.
4. Saved gateway requests resume from their original checkpoints. Older
   `refreshing` deposits retry through Clear402 with the original token,
   retry key and expiry. A `ready` deposit waits for capacity or a pending
   withdrawal or assignment to finish. The balance, proof index and receipt
   update atomically. Investigate `review` entries before issuing another QR.

For a new installation that wants a public service identity, run
`docker compose run --rm --no-deps app python identity.py init` once
against an initialized vault. Inspect it with
`docker compose run --rm --no-deps app python identity.py info`.
Never reinitialize an existing identity or vault.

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
records the charge, change and next step together. The ten most recently active Taskwells
per credit retain their completed versions and latest unsuccessful revision.
A revision references a completed metered report in the same locked balance.
Only the original instructions (or the selected request if the original was
deleted), selected answer and follow-up are sent to the same model. The
gateway receives no previous receipts as context. The current rate version
and Standard limit are verified for a new purchase. Revision history uses
the existing encrypted record format with optional parent and root IDs.
Text history is limited to 6,000 characters and coding payloads to 65,536
canonical characters. Oversized revisions fail before reservation.
Saved requests and answers are visible to the signed-in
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

Open **Compare rates** and refresh. Each gateway must serve a Clear402
version 1 directory at `GET /info`. Taskwell follows only public model
catalogue links on the same HTTPS origin. Fixed offers are cross-checked
against the advertised `GET /api/terms` and installed credit identities.
**Compare metered rates** reads only the advertised text and coding catalogues.
Discovery cannot redirect a purchase or recovery request. Missing or stale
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

## Metered Qwen assignments

With hosted balances and assignments already enabled, set
`TASKWELL_METERED_ASSIGNMENTS=true` and recreate the app to allow new
metered work. The flag defaults to false. No new database or key is needed.
Keep the existing vault, balance key and session settings. Disable new
purchases by reverting this flag while leaving hosted assignments enabled
for recovery. Resolve pending purchases before rolling back to older code.

The authenticated `/balances/qwen` endpoint verifies the primary Clear402
catalogue. Only `metered-openrouter-qwen3-coder` with Clear Brazil Inference
Credits is eligible. The hosted UI requests three-rate support with
`X-Taskwell-Pricing: metered-v2`. Reload older tabs after upgrading.
Taskwell accepts the original one-credit-per-token offer and verifies
`metered-v2` rates for uncached input, cached input and output. The
cached rate can range from zero through the uncached rate. The output
rate must be positive. The catalogue, confirmation and unpaid quote must
agree on the rate version. A settled receipt must include the cached
subset of total input for v2. Taskwell applies the saved rates, rounds
the combined cost up once and checks the charge and returned change.
Missing or inconsistent usage after payment keeps the token reserved.
The hosted workspace and Test Drive select Standard automatically for new
wizard requests. They use the lowest of 10,000 credits, the gateway maximum
and the largest eligible token. When input is free, the maximum also
reflects the cost of the route’s full output limit rounded up to whole credits. The user reviews the rate and maximum charge.
The API still binds the rate version, mode and maximum charge to the purchase. Taskwell
reserves the largest single token (up to 100,000 credits), enforces a
10,000-credit per-call ceiling and requests up to 16,384 output tokens
or the lower published route limit. Standard subtracts the cost of a conservative
input estimate at the uncached rate from the budget before allocating output and may stop before
payment. Opt-in pass-through keeps the same charge cap while allowing
the full output limit. Recovery keeps the exact saved body and quote,
including older 512-token requests.

For pending purchases, Taskwell displays recognized Clear402 failure codes
as messages and reports numeric token counts when supplied. Output cutoff,
timeout, provider outage and invalid response are diagnostic information.
None proves a zero charge. Use **Cancel and verify release** before starting
a replacement assignment. A change refresh resumes independently.

An unpaid quote failure releases the reservation. After tender, resume
the saved request or verify cancellation through Clear402. A timeout
alone never releases credits. Once settled, Taskwell records usage and
the charge, stores change encrypted and retries only the saved gateway
refresh within its recovery window. Keep the vault intact for review
if the window expires. Never resubmit the assignment to clear a pending
payment. No direct mint access or OpenRouter key is needed.

### Configuring hosted wizards

Edit the `wizards` list in `hosted/assignments.js` and rebuild the hosted app.
Give each entry a unique stable `id`, a friendly `name`, an exact `model` ID,
a list of approved `routes`, a short printable single-line `instruction`
and an `example` for the empty text field. The instruction and the user's
text share the 320-character limit. The example is never submitted automatically.

Web App Wizard and Game Wizard demonstrate reuse of a single Qwen route.
Planning and Recipe share the metered Mistral offer. The picker
derives eligibility, balances and prices from the existing funded offers.
A preset cannot enable a new payment route. Approve and test new models in
the assignment backend before adding presets. The hosted picker shows only funded wizards.
Saved work continues to use its original payment route.

### Recipe Wizard and Planning Wizard

The same `TASKWELL_METERED_ASSIGNMENTS` flag enables both Mistral wizards for
signed-in users and, when enabled, Test Drive. No extra provider key or
database migration is required. The rate endpoints are `/balances/mistral`
and `/testdrive/mistral`. They require the corresponding session and
`X-Taskwell-Pricing: metered-v2`.

Taskwell reads the text catalogue through Clear402 `/info` and verifies
`metered-openrouter-mistral-small`, OpenRouter Mistral Small 3.2 and the
Clear Brazil Inference Credit identity. It requires free cached and uncached
input and one credit per output token. If unavailable, it never substitutes
a fixed-price route. Each wizard uses one standard request.
The current output rate limits the maximum to 4,096 credits or less if the available tender or gateway limit is smaller.
Taskwell enforces the gateway limits and its own 10,000-credit call ceiling.
The current offer allows 4,096 output tokens and a 100,000-credit tender.

The unpaid quote binds the exact Clear402 chat system message and user
text. A change to that system message requires updating the client verifier.
Existing purchases resume from their saved terms. Use the original payment
recovery controls for a pending reply or change refresh.

With metering enabled, new fixed-price submissions are blocked, including
from older tabs. Saved fixed-price work can still resume or cancel on its
original route. Turning off metering restores the legacy fixed-price picker.

### Local Wizard

Local Wizard runs on Boumster through Clear402. Taskwell needs no direct
Ollama connection or provider credentials. The existing metered assignment
flag enables discovery through `/balances/local` and, for Test Drive,
`/testdrive/local` with the same session and pricing checks as Mistral.

The wizard requires `metered-boumster-qwen25-coder-7b`, Ollama
`qwen2.5-coder:7b` and Clear Brazil Inference Credits. Each standard chat
request costs 500,000 credits per million output tokens. Input and cached
input are free. Round up once per answer to a whole credit, so 71 output
tokens cost 36 credits. The 2,048-token maximum costs at most 1,024 credits,
capped by available funds. During a rate change, the prior one-credit-per-token
offer remains supported and saved payments keep their original terms.
Taskwell verifies the 8,192-token context for this offer and preserves the
previous 512-output, 2,048-context profile for older quotes. It rejects oversized revisions
before reserving funds. Existing recovery and change refresh use Clear402.

### Market Research Wizard (legacy fixed-price configuration)

Enable the optional rate in Clear402's `rates.example.yaml` on the gateway,
keeping existing rates and change limits. Taskwell checks the named
`inference-sonar-pro` route, OpenRouter model `perplexity/sonar-pro`,
Clear Brazil Inference Credits, a price of 1 and a tender limit of 100,000.
Clear402 must support refreshing Inference Credit change up to this limit.
No Perplexity or OpenRouter secret belongs in Taskwell. The wizard buys one
report with no separate paid outline or draft. Check its links in history.
If service is interrupted, use the original Taskwell recovery controls.

### Anonymous Test Drive

Set `TASKWELL_TESTDRIVE=true` alongside hosted balances and assignments
to enable the homepage link and `/testdrive`. This opt-in uses the same
Clear402 gateway, encrypted ledger and proof registry. Guest owners have
a separate namespace and no Keycloak session. Keep the vault key stable.
The default is off. Do not disable the guest routes while visitors have
outstanding funds or work.

A signed Secure, HttpOnly cookie grants access in the original browser for
24 hours from opening the page. The deadline is absolute. The last ten
minutes are reserved for recovery and returning funds. Use a trusted proxy
that overwrites X-Forwarded-For. The per-process throttle allows 30 writes
and 120 reads per address per minute. Apply public traffic controls at the
proxy as well. Avoid logging request bodies, cookies or responses.

One successful deposit funds one Taskwell and its metered revisions.
The guest vault rejects a second independent purchase. QR funding and
account transfers are unavailable. A completed metered result keeps one
refreshed token available to revise any completed version in this visit.
Collect change uses the existing withdrawal transaction. Once pending, the
token can only be retrieved or acknowledged through the handoff flow.
An earlier pending return never becomes spendable again. Fixed-price work
and unsuccessful first attempts retain automatic handoff.
Never acknowledge until the receiving wallet confirms redemption. Finishing
removes the report from the active ledger only after remaining credits are
accounted for. Cookie expiry ends access, not encrypted record retention.
Unfinished records and proof reuse protections remain in the ledger.

### Clearing a guest visit

The separate `POST /testdrive/clear` action can discard unused credits and
uncollected change after an explicit loss acknowledgment. It verifies the
guest cookie, origin, CSRF token and reviewed balance versions. A changed
balance, active assignment, deposit or funding operation blocks the reset.
The normal finish action still requires the credits to be accounted for.

The reset replaces the encrypted guest data with a closed marker to reject
late deposits and expires the guest cookie. Proof reuse protection remains.
The reset does not erase backups, downloaded files, the system clipboard,
browser navigation history or signed-in account data.
