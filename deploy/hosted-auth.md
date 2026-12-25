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
