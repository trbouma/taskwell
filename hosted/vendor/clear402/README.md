Clear402 Python Agent SDK by Tim Bouma, from trbouma/clear402 at
7b2b753ea3484909d1df3fe7e5bc35a0755ebec9, sdk/clear402_agent.
The client and protocol modules are pinned to the same revision as the local
harness. Hosted Taskwell supplies a vault transaction adapter instead of the
local SDK store. The hosted environment uses cbor2 6 with strict decoding
limits in protocol.decode. Keep that hardening when syncing these files.
Hosted policy also pins the provider and checks chat operation, payment
method and zero Clear fees on every fresh purchase. The local SDK is unchanged.
