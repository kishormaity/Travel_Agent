# K01 baseline and access diagnostics

## Baseline

On feature/wayfarer-v2-reliability at d19276c713338b9338c514b3e93a6f735c2304f9, reviewed IMPLEMENTATION_CONTEXT, I09, I11, I12, J01 to J19, the archived code, tests and both J3 runs. Verified ZIP CRC, all manifest hashes and local payload correspondence before editing. The original J patch passed forward cached and reverse working tree checks for all 49 paths. Index empty. No Phase J checkpoint.

| ZIP | Manifest payloads | SHA-256 |
| --- | ---: | --- |
| J | 290 | 0d1ba6e7f8e134a57e9de9c059ba1ef4115697d005d72aa33fafa0c97974b73b |
| J3 | 11 | a35230a2bf33c213c78a9817ebb2a995f11cffa39c5ada4692e5cf5dc9ae5cd6 |
| J3 final | 14 | 463775b93b970c9d8c312f106e3f24c89354a090888bd11372f1b6589c9fd84a |

## Access attribution is UNKNOWN

The two retained event logs show one initialization per host. FareEagle returned 403 after 1532 ms in the first run. MAQAMI, TicketLens and OctoTrip Rental Cars returned 403 after 390, 735 and 1250 ms in the independent run. No initialized notification, discovery or search followed. Each quota map is empty.

The J3 probe used direct Python HTTPSConnection, POST with anonymous MCP 2025-06-18 initialization, JSON content and JSON or event-stream accept headers. It did not configure a proxy or use the application transport. It classified 403 before reading the content type or body. The retained category combines auth and denial. No challenge details, server, Via, proxy, request ID, certificate chain, content type or body were recorded. Empty numeric quota maps cannot establish headroom. Similar results are compatible with common egress filtering, intermediary rules or independent service policies. No evidence locates the refusal. Current proxy settings would not reconstruct the original route. No requests or routing changes made during K1.
