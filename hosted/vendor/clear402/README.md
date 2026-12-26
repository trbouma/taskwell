Clear402 Python Agent SDK by Tim Bouma, from trbouma/clear402 at
7b2b753ea3484909d1df3fe7e5bc35a0755ebec9, sdk/clear402_agent.
The client and protocol modules are pinned to the same revision as the local
harness. Hosted Taskwell supplies a vault transaction adapter instead of the
local SDK store. The hosted environment uses cbor2 6 with strict decoding
limits in protocol.decode. Keep that hardening when syncing these files.
Hosted policy also pins the provider and checks chat operation, payment
method and zero Clear fees on every fresh purchase. The local SDK is unchanged.

Hosted default Clear routes use the unit as the local route key. Keep
protocol.selector for both preflight and paid requests, including retries.
Default offers require the exact mint and unit and no route ID in terms.
Named offers retain their original route query and policy serialization.

Hosted protocol and client retain the gateway's provider_unavailable and
purchase_cancelled hints for display only. The assignment controller
verifies cancellation separately. Neither hint authorizes a release.

Keep direct mint discovery and refresh disabled in the hosted SDK.
Taskwell's GatewayChange adapter verifies the pinned Clear402 offer and
handles both new and pre-gateway refresh checkpoints. Preserve the
original token, retry key and deadline when resuming a purchase.
