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
