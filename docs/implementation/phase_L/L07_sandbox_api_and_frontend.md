# L07 sandbox api and frontend

## Interface

POST /api/v1/trips/{trip_id}/sandbox requires the normal bearer. The strict JSON command permits operation and optional offer_id and approval_id UUIDs. No generic adapter method, arbitrary URL, payment or cancellation path exists.

| Operation | Required context | Result |
| --- | --- | --- |
| status | Owned saved trip | Current view, including unresolved claims |
| offer | Current offer ID if one exists | Versioned demonstration |
| approve or reject | Latest reviewed offer ID | Single decision |
| simulate | Approved offer and grant IDs | One local attempt |
| reconcile | Offer with pending attempt | Inspect synthetic evidence |

The itinerary keeps the real booking unavailable notice. Open booking sandbox loads the current saved trip state. The amber panel labels the fictional stay and shows trip revision, dates, guests, room, base price, taxes, fees, total, cancellation and expiry. The approval and simulation controls are separate. Refresh after a lost response. Check simulated outcome inspects pending evidence. No real PNR, payment button or real inventory is provided.

The Chrome test exercised saved history and SSE, opened a synthetic offer, approved it, restarted FastAPI, refreshed the status and completed the simulation. See sandbox and simulated screenshots in the evidence folder. The bearer remained in the open browser tab.
