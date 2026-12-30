<p align="center">
  <img src="assets/taskwell-logo.svg" width="144" alt="Taskwell">
</p>

# Taskwell

**Stop prompting. Start assigning.**

Taskwell is a prepaid work assistant in the [Mainstay family](https://mainstay.safebox.dev/product-family/).
A **Taskwell** is a piece of work with a budget. Describe the result you
want, choose a wizard and review the maximum charge. Taskwell buys answers
through [Clear402](https://trbouma.github.io/clear402/), saves progress
and keeps the change available for your next Taskwell.

The [hosted preview](https://taskwell.safebox.dev) lets you sign in through the
existing OakGate realm. One **User Session** gives you access to My Taskwells.
You can select among several **Inference Sessions** at Clear402, each with
its own Session API Key, credit identity, compatible models and prepaid balance.
Signing out leaves those balances intact.

See [choosing an Inference Session and comparing rates](website/sessions.md)
and [hosted sign-in and deployment](deploy/hosted-auth.md).

### How a funded harness works

Give Taskwell a [Credit Key](https://trbouma.github.io/clear402/milestone-025/) (a prepaid Cashu token). The harness can then buy individual
answers through Clear402 without a wallet connection or a model provider
API key. Keycloak identifies the hosted user. The token pays for inference.

For example, submit a 10-credit token for a one-credit model call.
Clear402 returns an answer and a new nine-credit token. Taskwell checks
the amount and credit identity and keeps the refreshed token for the next
call. For purchases with change, hosted and local Taskwell verify
the Clear402 Funding Gateway offer before paying and send change through
`POST /v1/funding/refresh` at `compute.safebox.dev`. The gateway sees the
replacement token. If interrupted, resume with the saved refresh key and
deadline. Clear402 forwards the original retry key to the mint, including
when you resume an older purchase. An exact payment leaves
no change. Protect the token like a secret. Anyone with a copy can spend it.

The hosted app keeps tokens and pending purchase details together in an
encrypted SQLite vault. The saved request lets Taskwell resume an interrupted
payment without starting another purchase. The local harness uses its own
private storage.

### Top up by QR with OakGate

When QR funding is enabled,
open **Manage credits**, select the credit balance, enter an amount and
choose **Show payment QR**. Use **Scan** in OakGate, check the mint and
amount, then approve once. Taskwell shows the new balance after the mint
refreshes the payment. If interrupted, reopen the same balance to check
the request before paying again.

The optional [Clear402 Funding Gateway](deploy/hosted-auth.md#clear402-funding-gateway)
handles QR top-ups for all six hosted balances. Clear Brazil supplies
Inference Credits and Clear Brazil credits. The Beelink Clear mint supplies
ImagineIF Credits, Compute Credits, Clear Credits and Satellite Shares.

With 75 ImagineIF Credits already saved, adding 100 normally leaves one
encrypted token worth 175. Only the 100 counts as new funding. Each credit
type stays separate. Taskwell only contacts Clear402 for payments. It validates
the credit identity and QR recipient locally. It needs no relay connection,
Acorn pairing or camera. Operators upgrading from direct QR reception
should [check for unfinished requests](deploy/hosted-auth.md#upgrading-from-direct-qr-funding).

### Hosted working balances · Phase 5A

With the [optional balance service](deploy/hosted-auth.md#hosted-working-balances-phase-5a)
enabled, sign in and choose **My Taskwells** → **Manage credits**
(or **Available Credits** when Taskwells are disabled). Paste a fresh
Bech32m (`cashub1…`) or `cashuB` token for a supported credit. Taskwell detects the matching credit on the server,
regardless of the balance on screen. Check the amount, mint and destination
before choosing **Confirm and exchange**. Tap **Review token** if the
inline review does not appear. Review alone never spends the token.

On confirmation, Taskwell exchanges the token through the Clear402 Funding
Gateway. The mint spends the original proofs and returns a fresh token of
equal value. Taskwell verifies the replacement before adding it to your
balance. The original copy can no longer be redeemed in OakGate.

If interrupted, reopen **Available Credits**, select the pending balance
and choose **Resume deposit** promptly, within 24 hours of confirmation.
Do not paste or spend the original again. Older deposits are unchanged
and may include tokens already redeemed elsewhere. **Cash out** returns one
stored token at a time. Redeem it in a compatible wallet before
confirming removal. Reopen a pending cash-out after an interruption.

**Sharing Clear credits** defaults to Bech32m in My Taskwells and Test Drive.
Choose **cashuB** in the sharing menu for a wallet that needs the original
format. Both copies spend the same credits. Changing the format does not
create another withdrawal. Keep either copy private.

### Hosted funded assignments · Phase 5B

When [hosted assignments](deploy/hosted-auth.md#hosted-funded-assignments-phase-5b)
are enabled, open **My Taskwells**. Under **New Taskwell**, choose
a wizard and its funding balance. Each wizard
adds visible instructions to the task and uses the selected route’s normal
budget and recovery rules. With metered assignments enabled, the hosted
workspace and Test Drive accept Clear Brazil Inference Credits for new work.

| Wizard | Model through OpenRouter | Result |
| --- | --- | --- |
| Recipe | Mistral Small 3.2 | Printable recipe card |
| Planning | Mistral Small 3.2 | Timeline, responsibilities and checklist |
| Web App | Qwen3 Coder | Self-contained HTML app |
| Game | Qwen3 Coder | Playable HTML game |

Choose **Do a Taskwell** to review the maximum charge and rate before
confirming. Each wizard requests one answer. Taskwell automatically uses
Standard mode and limits the maximum charge to the largest eligible
Credit Key, the gateway limit or 10,000 credits, whichever is lowest.
With free input, it also accounts for the longest possible answer. At one credit per output
token with free input, a 350-token recipe costs 350 credits.
The budget is the maximum charge. Fixed-price wizards are hidden in this
mode. Saved work, recovery and withdrawals remain available.

In **Taskwell History**, open any completed result, including an older
fixed-price report, and choose **Continue Taskwell**. Select **Wizard and
model** and **Pay with**, then describe your change. **Review changes**
shows the destination and current price before you approve one new answer.
A working balance or funded Inference Session can pay even if the original
funds are gone. **View previous version** opens the result you worked from.
In Test Drive you can switch compatible Wizards using the visit's remaining
credits until you collect change or enter the last ten minutes of the visit.

Hosted Taskwell sets no credit ceiling on the sum of your tokens. Each
credit identity can hold up to 100 tokens. A single QR request or pasted
token can add up to 100,000 Clear Brazil Inference Credits or 1,000 units
of any other supported credit. Either model can take one token up
to 100,000 credits. The charge cannot exceed 10,000 credits per call.
**Clear402 receives the entire
selected token** and returns change. The spending limit caps authorized
charges. It cannot limit the value exposed to the provider if a payment
fails. Start small. Keep secrets out of instructions and drafts.

Work continues after you leave. Reopen **My Taskwells** to see
active tasks and up to ten saved reports per balance. Each entry shows
the model, provider, credit type, spending limit and actual charge.
Expand a report to read the final answer and earlier steps. A pending
payment reserves its token. Choose **Resume saved purchase** to recover
the same step. If review is required, contact the operator. Creating another
Taskwell can incur new charges. The hosted reports stay in Taskwell's
encrypted balance store. No OakGate wallet permissions are needed.

## Who manages the work?

In a typical chatbot conversation you steer each turn. You might ask
for a menu, then request a shopping list and finally ask for a cost check.
For a Taskwell, you describe the overall result and approve a budget.
The harness coordinates those steps, saves the drafts and tracks what
each call costs. You review the result. A chat interface can run an agent
too. The distinction is who manages the steps.

[Visitor introduction](website/index.md) · [001 — Funded Agent Harness Architecture](docs/001-funded-agent-harness-architecture.md) · [002 — Taskwell in Action](docs/002-taskwell-in-action.md) · [A funded task](website/funded-task.md)

[Taskwell in Action](website/milestone-002.md) follows a live ten-credit
balance through two Taskwells and a recovered final payment. Nine calls
settled and one credit remained.

[003 — Prepaid Knowledge Work and Sponsored Intelligence](docs/003-prepaid-knowledge-work-and-sponsored-intelligence.md)
sets out Taskwell’s focus on everyday writing and planning. The
[visitor overview](website/milestone-003.md) follows a volunteer who could
use a neighbourhood association’s credits to plan a repair café.

[004 — Provider Independence, Credit Acceptance and Inference Rate Discovery](docs/004-provider-independence-credit-acceptance-and-inference-rate-discovery.md)
introduces read-only rate comparisons. The [visitor overview](website/milestone-004.md) shows what
eight credits could buy at two different rates.

[005 — Funded Assignments, Metered Intelligence and Subagent Allowances](docs/005-funded-assignments-metered-intelligence-and-subagent-allowances.md)
records a live Standard-mode Taskwell using Qwen3 Coder through OpenRouter.
The Bitcoin Savings Calculator cost 2,637 Inference Credits. The
[visitor overview](website/milestone-005.md) explains the receipt and
how Taskwell saved 97,363 credits in change.

[006 — QR Funding and Nostr Payment Settlement](docs/006-qr-funding-and-nostr-payment-settlement.md)
traces a 99,000-credit OakGate payment from the QR request to the stored
token. [Follow the payment](website/milestone-006.md) through Spurline,
Clear Brazil and Clear402.

[007 — One User Session, Multiple Inference Sessions](docs/007-one-user-session-multiple-inference-sessions.md)
explains how Taskwell matches a Credit Key to a managed balance and asks
for confirmation before creating or topping up an Inference Session.
[Follow three Credit Keys across two balances](website/milestone-007.md).

[008 — Credit-Aware Service Discovery](docs/008-credit-aware-service-discovery.md)
explains how Taskwell finds Wizards across funded Inference Sessions.
Choose a Wizard and model. Taskwell selects a compatible balance automatically.
Review the credit and rate, or use **Change credits** before approving.
[Compare the same answer across two credits](website/milestone-008.md)
and see why one model can have two prices.

### Use a completed HTML Taskwell

Expand a completed report under **My Taskwells**. When the final answer
contains a complete HTML document, either directly or in a single HTML
code block, Taskwell offers **Preview**, **Download HTML** and **Copy Code**.
These work on saved answers without another model call or payment.
Expand **HTML source** to inspect the original response.

Preview runs inline JavaScript in a sandbox. Use self-contained HTML with
inline styles and scripts. External libraries, remote images and API calls
are blocked. Close the preview to discard its state. Avoid entering sensitive
data. Downloaded code runs outside the sandbox when opened, so review it first.

### If a hosted provider is unavailable

Under **Taskwell History**, retry the saved purchase later or choose
**Cancel and verify release** when offered. This works for a single
Clear token that covers the exact price or includes change. Taskwell keeps the funds
reserved until Clear402 blocks the old retry and checks that the mint
reports all the proofs unspent. If confirmation is lost, reload and
retry cancellation. Completed steps remain charged and their drafts
stay in the cancelled report. Starting again with another model
requires your approval and a new spending limit.

## Compare rates without spending

Choose **Rates** in the web or terminal app, or run this command without
opening a working balance.

```sh
poetry run python -m taskwell rates
```

For metered text and coding offers, choose **Rates → Metered rates** or run

```sh
poetry run python -m taskwell rates --metered
```

The hosted interface includes **Compare metered rates** under **Compare rates**.
Each comparison starts at the configured gateway’s `GET /info` directory.
Taskwell follows the advertised fixed, metered text or metered coding
catalogue on that gateway. An absent service has no offers. An unavailable
directory or invalid link is reported without guessing another endpoint.

Taskwell reads the public Clear402 model catalogues and shows uncached input,
cached input (when offered) and output rates, spending limits and sample costs for 1,000 uncached input and
250 output tokens. This comparison never submits a token or reserves funds.
The hosted [Qwen pilot](deploy/hosted-auth.md#metered-qwen-assignments)
can separately enable one metered answer from the primary gateway.
Choose **Web App Wizard** under **New Taskwell** and review the maximum
charge and Credit Key value before approving. Taskwell limits the requested
answer to fit the approved amount. The local apps
and additional comparison providers remain read-only for metered rates.

The fixed-price check fetches public offers from `https://compute.safebox.dev` and
compares them locally with a sample of ten Clear Brazil Inference Credits.
To compare other Clear402 deployments, set `TASKWELL_DISCOVERY_ORIGINS`
to a comma-separated list of up to five trusted HTTPS origins before
launching Taskwell. This replaces the discovery list only.

Prices are snapshots. A matching credit name alone is insufficient.
Taskwell compares the mint, unit and full keyset and shows the upstream
provider separately from the service. Cashu sats and Lightning are
display-only. Discovery origins never grant permission to spend.

### Compare independent gateways in hosted Taskwell

Open **My Taskwells → Compare rates**. Start with a credit to see
models or select a model to compare its rates by credit. Each result shows
the gateway URL, upstream provider, per-call price and change terms.
Taskwell groups identical model IDs and sorts prices within the same
credit. Different credits have no implied exchange rate.

Hosted deployments always retain `https://compute.safebox.dev` for new
Taskwells and recovery. An operator can add up to four comparison
gateways via [hosted configuration](deploy/hosted-auth.md#additional-comparison-gateways).
Only recognized Clear credits appear. Additional gateways are read-only
even if a route matches an approved Taskwell exactly.

## Choose an offer before funding

Choose **Provider, model and credits** on the new balance form or **Offer**
in the terminal. Each option is a complete Clear402 route at
`https://compute.safebox.dev`. Every answer costs one credit, with no
additional fee. A task including revisions can spend at most ten.

| Provider and model | Token to load | Funding | CLI offer |
| --- | --- | --- | --- |
| OpenRouter · Mistral Small 3.2 (default) | Inference Credits from Clear Brazil | 1–10 with change | `inference-mistral` |
| Numes · DeepSeek V4.1 Flash | Inference Credits from Clear Brazil | 1–10 with change | `inference-deepseek` |
| Numes BTC · Mistral Small 24B (2501) | Inference Credits from Clear Brazil | 1–10 with change | `inference-numes-mistral-24b` |
| Numes BTC · Llama 3.1 8B Instruct | Inference Credits from Clear Brazil | 1–10 with change | `inference-numes-llama-8b` |
| Numes · DeepSeek V4.1 Flash | Clear Brazil credits | Exactly 1 per call | `brazil-deepseek` |
| Ollama · Gemma 3 1B | ImagineIF Credits | Exactly 1 per call | `imagineif-gemma` |

For an exact-payment route, load a fresh single-credit token for each
step. After a confirmed step, use **Top Up** and **Resume** to continue.
If a payment is pending, resume the original purchase before adding funds.
A typical Taskwell needs three to six separate calls.

```sh
poetry run python -m taskwell --name fair create --offer imagineif-gemma
poetry run python -m taskwell --name fair status
poetry run python -m taskwell --name fair top-up --amount 1 --clipboard
poetry run python -m taskwell --name fair run
```

Saving binds the offer to this balance. **New Taskwell**, revisions and
recovery use the same policy. To change offers, create another balance.
Existing balances need no migration. The hosted preview remains a simulation.

## What can I try?

The [homepage](website/index.md) includes a browser simulation. Give an
agent two credits to compare two garden proposals. Once it spends the
second credit, you decide whether to fund the comparison. No real tokens
or model calls are involved.

## Run the local web interface

On macOS with Python 3.12 or 3.13 and Poetry, run these commands from
the repository root.

```sh
poetry install
poetry run taskwell-web
```

Keep the terminal open. The launcher opens a private link on this Mac.
Use `poetry run taskwell-web --no-browser` to print the link without
launching a browser. Anyone with the link on this Mac can operate the
balance and use the clipboard actions. Keep it private. The server listens
only on `127.0.0.1`. Do not publish or forward that port.

- Select a saved balance in the sidebar or name a new one. Enter a
  one-line description of up to 320 characters. Saving is free.
- **Top Up** reads a fresh token from the Mac clipboard after confirmation.
  **Do a Taskwell** asks separately before spending. Clear402 and the
  model provider receive your instructions and drafts.
- Watch progress, **Pause** before the next call, or **Resume** the same
  purchase. The browser shows the saved report or available pending drafts.
  Reports, revisions and drafts display formatted Markdown. Choose
  **Show Markdown** to see the saved source. Switching views costs no
  credits. Raw HTML, links and external images stay inactive.
  **New Taskwell** reuses the change. **Cash out** closes the balance and
  copies the token to the Mac clipboard.
- The web interface and terminal console share the same local files and
  exclusive balance lock. Use one at a time. Choose **Refresh** after
  changes in the other interface. Tabs on the same server share a selection.
- Closing the tab leaves work running. Use **Pause** to stop before the
  next purchase. Press Ctrl+C in the launcher terminal to stop the server
  after the current operation. Restart to get a new private link.

The public documentation contains a simulation. Local balances and payment journals stay in
the local app. The optional hosted vault is separate.

## Run the terminal console

On macOS with Python 3.12 or 3.13 and Poetry, run these commands from
the repository root.

```sh
poetry install
poetry run taskwell
```

1. Give the working balance a short name such as `book-fair`. Enter a single line of
   up to 320 characters, for example *Plan a Saturday book fair for 40
   neighbours with $300. Include a timetable and volunteer roles.*
   **Save** locks the Taskwell to that name locally. Saving is free.
2. For the default offer, copy a Clear Brazil Inference Credits token from OakGate. Enter its
   exact value (1–10) beside **Top Up** and confirm the clipboard import.
   Clear the clipboard afterwards. Keep the token out of the Taskwell.
3. Confirm **Do a Taskwell** to send the task to the selected model through Clear402.
   One planning call, one to four drafts and a final answer cost **3–6
   credits** at one credit per call. If the proposed steps are invalid,
   Taskwell uses two drafting steps. The agent produces text only. It
   cannot browse, open files, place orders or execute commands.
4. **Pause** stops before the next call. **Quit** waits for active work
   to reach a safe stopping point. Enter the same name and choose **Open**
   to recover progress, then **Resume**. A pending payment must be
   resumed promptly with its original journal. Each Taskwell has a
   ten-credit cap, including top-ups.
5. **View** shows the current report. Scroll with Page Up and Page Down.
   Choose **New Taskwell** to reuse the remaining balance.
   Choose **Do a Taskwell** and confirm before spending. **New** starts a
   separate balance and leaves the previous one intact.
6. **Cash out** permanently closes the named balance and copies its change
   to the Mac clipboard. Import it once in OakGate. **Re-copy** retrieves
   the same bearer token.

### Refine a completed Taskwell

Open a balance with a completed report in the browser or terminal console.
Choose **Refine Taskwell**, enter one line of up to 320 characters and review the
charge. For example, after receiving a business plan, ask for a follow-up.

> Keep the startup budget fixed. Show how many coffees per day we would
> need to sell if the monthly rent increased by $500. State your assumptions.

Each confirmed revision costs **one credit in the saved unit**. Taskwell asks for
an updated answer in one call. It keeps the original Taskwell, the latest
answer and as much earlier context as fits the service limits. Long drafts
and older requests may be shortened. Changes you make directly to a Markdown
file do not enter the conversation.

- Each revision counts toward the original ten-credit Taskwell cap.
  If five credits went to the initial report, at most five revisions remain.
  **Top Up** adds funds without resetting the cap.
- The newest report includes the requests and responses, newest first,
  followed by the original answer. Earlier files remain intact. For example,
  `result-2.md` gains a sibling named `result-2-revision-1.md`.
- **Resume** retries an interrupted revision with its saved purchase ID.
  Avoid submitting the same change as a new request.
- **New Taskwell** starts fresh without the previous conversation.
  Request any revisions to the current task before moving on.

The CLI also prompts for a change and confirmation.

```sh
poetry run python -m taskwell --name book-fair revise
```

### Reuse a working balance

For example, if your first task spends four of ten credits, the next
task starts with six. After a restart, enter the original balance name,
choose **Open**, then **New Taskwell**. No clipboard transfer is needed.
You can top up before or after saving the next task.

Each balance handles one Taskwell at a time. Finish the current task
and resolve any pending purchase before starting another. The encrypted
budget stays in place. Each task has its own purchase IDs and checkpoints.
The first report remains in `~/.taskwell/<name>/result.md` (or
`barbecue.md` for the original CLI). Subsequent reports are saved as
`result-2.md`, `result-3.md` and so on in the same directory. Earlier
reports show the balance at completion. Use **Open** for the current amount.

From the command line, `next` prompts for the new instructions and saves it
without spending. The following example uses an existing completed balance.

```sh
poetry run python -m taskwell --name book-fair next
poetry run python -m taskwell --name book-fair status
poetry run python -m taskwell --name book-fair run
```

The console can open the original `barbecue` run by name. It retains its
original workflow and report. The CLI commands below also work for saved
custom runs. The run marker, checkpoints and reports include plaintext
task data. Clear402 and the model provider see task text when you run it.
Keep sensitive information out of the Taskwell.

### Top up a working balance

Open the balance by name. The field beside **Top Up** starts at the
maximum you can add. For example, after a completed Taskwell leaves
one credit, you can add up to nine. Issue a fresh Clear Brazil Inference
Credits token in OakGate, copy it and enter the **amount being added**.
Review the old and new balances, confirm, then clear your clipboard.
The same action is available from the CLI for an existing balance.

```sh
poetry run python -m taskwell --name book-fair status
poetry run python -m taskwell --name book-fair top-up --amount 9 --clipboard
```

During an unfinished Taskwell, the credits already spent plus the
working balance cannot exceed ten. After completion you can replenish
the balance to ten for the next Taskwell. A full or closed balance,
pending purchase or incomplete recovery blocks top-ups.

Taskwell checks the amount, mint, unit, keyset and proof overlap against
the named budget locally. It packages existing and new proofs into one
token in the encrypted journal. No mint swap or model call occurs.
Only use fresh tokens you control. The mint checks spendability at
payment time, so a previously spent proof can block the combined payment.
Never spend a copied token elsewhere after loading it.

### If a purchase is pending

Taskwell retries the saved purchase after three seconds and again after
eight seconds. **Pause** interrupts a retry wait. Once retries stop, open
the original balance to see the current step, completed steps and locked
credits. **Drafts** shows any saved sections locally for free. These are
partial results and may still need review.

- **No confirmed answer** means the outcome is unknown. A provider timeout
  or truncated reply can occur before settlement. A lost response can also
  occur after settlement. Keep the journal and use **Resume** with the same
  balance. If it keeps failing, investigate the gateway before trying again.
- **Change refresh pending** means the gateway has returned change.
  Resume promptly within the mint recovery window.
- **Settlement pending** means the SDK is waiting for settlement.
  **Review required** means you should preserve the original files for
  reconciliation.

Do not reload, cash out or start another task against a pending balance.
Taskwell preserves the saved request and purchase ID across restarts.
New final-answer prompts ask for a concise synthesis to reduce the risk
of hitting the provider's output limit. This cannot alter a saved purchase.

## Community barbecue prototype

The Python CLI runs a LangGraph workflow for a community barbecue for
50 people. The $1,000 event budget is a planning constraint. The agent
can spend at most **10 Clear Brazil Inference Credits** on Mistral Small
3.2 through Clear402. It cannot place orders or spend dollars.

Mistral groups and orders six topics. Taskwell accepts groups of one or
two topics, with menu before shopping before expenses. If the model
returns an invalid plan, Taskwell uses the default six steps. Planning,
three to six drafting calls and one review cost five to eight credits at
the pinned one-credit rate. Taskwell assembles the drafts and review
locally. Treat the output as a draft. The renderer screens for obvious
indoor grilling suggestions. Verify the estimates, safety and corrections
before using the plan.

### Setup and offline tests

Use Python 3.12 or 3.13 and Poetry on macOS. The offline tests use
synthetic proofs and a simulated network behind the actual SDK.

```sh
poetry install --with docs
poetry run python -m unittest discover -s tests -v
poetry run python -m taskwell --help
```

### Paid run

Issue a single 10-credit Inference Credits token from Clear Brazil in
OakGate. Copy it to your Mac clipboard. Keep it out of prompts and shell
history. Use a fresh name for a new Taskwell. The default is
`barbecue`. The following example uses `picnic`.

```sh
poetry run python -m taskwell --name picnic fund --clipboard
poetry run python -m taskwell --name picnic status
poetry run python -m taskwell --name picnic run
```

Funding checks the token locally. Clear402 and the mint check spendability
during payment. Omit `--clipboard` for hidden terminal input. Clear the
clipboard after funding. The gateway sees the tender, and Clear Brazil
refreshes change at zero fee. The gateway and model provider see task text.
The CLI pins the route, mint, unit, keyset, price and model. A failed offer
check stops the run.

### Resume, refill or return change

- Use `status` to read local progress. A pending operation locks the token.
  The CLI retries pending steps at most twice per invocation. Wait before repeating `run` with the same name. It reuses the saved
  purchase ID. Never reload a pending payment. An interrupted mint refresh
  must resume within the mint’s recovery window.
- For a smaller starting token, use `fund --amount 3`. The original `fund` command
  still requires an empty budget. Use `top-up` to add to an existing balance.
- A completed run leaves change in Taskwell. Its report is
  `~/.taskwell/<name>/barbecue.md`. Repeating `run` on a completed task
  rebuilds the report without another purchase.
- To close the run and return idle funds, use
  `poetry run python -m taskwell --name picnic release`. This copies
  spendable value to the Mac clipboard. Import once in OakGate. Repeating
  release retrieves the same token. A closed run cannot spend again.
  Local clipboard exports default to Bech32m. Use
  `poetry run python -m taskwell --name picnic release --format cashuB`
  to copy the same token in the original format.
- Keep the private run directory and the separate local key at
  `~/.config/taskwell/<name>.key`. Both reside on the same Mac. The
  payment store is encrypted. Task checkpoints and reports contain
  plaintext. Do not copy a running budget, roll it back, or share the key.
  For review or missing state, preserve both locations and reconcile
  before proceeding.

### Funding roadmap

The barbecue CLI currently supports Clear credits only. The full
[architecture](docs/001-funded-agent-harness-architecture.md) includes
two additional options.

| Funding option | How the agent pays |
| --- | --- |
| Clear credits | Send a token from an accepted issuer and keep any change. |
| Cashu sats | Check the bitcoin price and mint fee against the sponsor’s limits. |
| Provider API key | Use a selected provider account under its billing rules. |

## Preview the documentation

Use Poetry 1.8.2 and Python 3.12 or 3.13. From the repository root, run

```sh
poetry install --only docs --no-root
poetry run mkdocs build --strict
poetry run mkdocs serve
```

Open [the local preview](http://127.0.0.1:8000/). Visitor pages live in
`website/`. The build includes the milestone briefs from
`docs/` so the website and repository share the same set of briefs.

## Publication

The documentation workflow checks pull requests and builds the site on
pushes to main. With GitHub Pages configured to use GitHub Actions,
the main branch deploys to https://trbouma.github.io/taskwell/.
