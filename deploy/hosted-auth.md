# Hosted Taskwell sign-in on Beelink

The [public preview](https://taskwell.safebox.dev) offers an optional sign-in.
The garden exercise still uses simulated credits. Signing in creates a private
Taskwell session and opens a greeting at `/account`. Refreshing resets the
exercise. Real assignments, wallet access, local files and the Mac clipboard
remain outside this deployment.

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

## Optional Acorn Connect pairing

Phase 3 pairs a signed-in Taskwell account with an existing OakGate wallet.
It does not expose the local harness, pay for an assignment or transfer records.
Leave pairing off until the OakGate Phase 3 schema and routes are ready.

Use the existing hosted Compose override. Supply the following values only
to the hosted app through the protected deployment environment. Keep them
out of Git, shell history, browser storage, support logs and model inputs.

| Setting | Meaning |
| --- | --- |
| `TASKWELL_ACORN_PAIRING` | Defaults to false. Enable explicitly with true. |
| `TASKWELL_ACORN_SECRET` | The registered Taskwell application secret, 32 random bytes as lowercase hex. Use the existing operator-held credential. |
| `TASKWELL_ACORN_BINDING_KEY` | A separate stable random 32-byte key as lowercase hex. Generate once and protect its backup. |

Keep both secrets independent of Keycloak. Missing or malformed keys leave
the pairing routes unavailable. Taskwell derives a pairwise account reference
from the authenticated issuer and subject with the binding key. A separate
session reference includes the per-session random CSRF value. Neither raw
identity claims nor the CSRF value are sent to OakGate. The durable mapping
and redemption receipt live in OakGate. Redis holds the ordinary session.
Losing or changing the binding key prevents rediscovery of existing links.
Do not rotate it without a migration. Recover or revoke old grants in OakGate.

After recreating the app, verify normal sign-in and sign-out, then test
**Connect Acorn** with a dedicated account. Use **Preferences → Connected
apps → Pair with Taskwell** in OakGate. Scan or paste the invitation, choose
the duration, request access, compare both screens and approve selected
permissions in OakGate. In the original Taskwell session choose **Check
approval → Finish pairing**. Verify the connection after another sign-in,
then disconnect and check OakGate. If either side reports an uncertain
outcome, check status before starting another request.

Camera capture starts only on request. Taskwell decodes frames in the
browser with the bundled [jsQR 1.4.0](https://www.npmjs.com/package/jsqr/v/1.4.0)
library (Apache 2.0, see `hosted/vendor/jsQR-LICENSE.txt`). The invitation
is submitted only when the user chooses Request access. Never log POST
bodies, bearer headers or invitation contents.

To pause, set `TASKWELL_ACORN_PAIRING=false` and recreate the web container.
Leave the keys and OakGate grants intact. Revocation remains available in
OakGate. Run the hosted tests from the hosted directory with
`poetry run python -m unittest`.

## Phase 4 — My Acorn

The hosted library is optional. Leave `TASKWELL_ACORN_RECORDS=false` until
OakGate's Phase 4 storage and routes are ready. Keep pairing enabled with
the same registered secret and binding key. Set `TASKWELL_ACORN_RECORDS=true`
and recreate only the Taskwell web app. An active pairing with the relevant
permissions is required. An expired or revoked grant needs fresh consent.

### Try the library

1. Sign in and select **My Acorn**. Choose report text size and sort order,
   then save the preferences.
2. Finish the hosted garden comparison and choose **Review and save to
   Acorn**. The exercise is a simulation. It spends no credits.
3. Alternatively, open a completed assignment in the local Taskwell web
   interface and choose **Download Markdown**. On the hosted library page
   choose that file or paste the finished text. The browser previews it
   locally. Check the title and content before selecting **Save to Acorn**.
   The hosted service never connects to the local workspace or journal.
4. Sign out and sign back in on another device with the same Taskwell
   account. Open a report by save date and ID. The library displays Markdown
   as text. It does not execute HTML, load embedded images or call a model.
   Use **Download Markdown** to keep a separate copy.

The library follows the permissions selected in OakGate. Listing returns
IDs only. Reading requires separate consent. With read access alone, enter
a previously saved report ID. Creation cannot overwrite an existing report.
Identical content and title return the original receipt. Edited reports
become separate entries. Preference updates use the last loaded version.
Reload and review a conflict before applying another change.

A successful save includes an Acorn receipt. For **Save pending**, keep the
tab open and choose **Retry the same save**. The pending request is kept in
memory only. Keep the original file and title until confirmation. Do not
rerun a paid assignment. An unresolved save can block further writes.
Acorn's pilot limits are 16 KiB per serialized payload, 48 KiB per collection
including receipts and 128 writes. Test with short reports.

Turn the records flag off and recreate the web app to hide the library
without changing sign-in or pairing. Use **Disconnect Acorn** or revoke
access in OakGate to end the grant. Stored records are retained.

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

Funding is an offline format and identity check. It neither authenticates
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

## Hosted funded assignments (Phase 5B)

This single-host pilot uses the existing Phase 5A database, encryption key,
session checks and Compose files. The default is off. No schema change,
Keycloak change, Acorn grant or new Redis data is needed. Never reinitialize
an existing vault. Back up and rehearse recovery of the current vault before
enabling payments. Keep the same host directory and key.

1. Build and check the hosted image with assignments off. Verify existing
   balances, sign-in, Acorn status and any pending cash-outs.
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
holder and readable by the server operator with the key. No automatic
Acorn synchronization occurs.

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

## Cancelling a pending change payment

Deploy Clear402 with the cancellation endpoint first. Hosted Taskwell
can request cancellation for a pending single Clear token before
settlement. It uses the original gateway, policy, quote, retry key and
token under the same worker lock as Resume. A matching zero-charge
receipt allows one atomic balance release with a cancelled report.
A lost reply leaves the reservation in place. Repeat cancellation to
obtain the same receipt. If the gateway already accepted the payment,
resume its original settlement. Never unlock or edit the vault manually.

Exact payments, pending settlement tickets, change refresh and operations
requiring review retain their existing recovery procedures. A provider
availability message never grants permission to spend again.
