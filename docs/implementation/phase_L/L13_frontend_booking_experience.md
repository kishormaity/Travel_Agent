# L13 frontend booking experience

## Walkthrough

My Trips retains its saved requests and adds an itinerary shortcut per trip. The amber panel preserves the booking unavailable notice and separates fictional examples from provider results and estimated budgets. No payment credentials, real checkout links, simulated tickets or invented progress indicators appear.

Open booking sandbox loads the default hotel. Flight demo and Hotel demo switch the active product. Review the exact offer, simulated total in INR, mandatory fees, taxes, cancellation terms, party, expiry and trip revision. Approve and Run simulation remain separate actions. An expired or declined unclaimed example can be reviewed again on a new version. A claimed attempt cannot be silently replaced.

Sandbox history shows the current and earlier versions. A detail view shows the stored event timeline. Confirmed examples have a SIM-prefixed reference labeled invalid for travel. Simulated payment is not applicable. Uncertain results offer inspection of the existing attempt. Transport and unresolved components offer an editable replanning draft. Return to itinerary closes the review. The associated saved trip remains selected.

The browser evidence covers an approval surviving a FastAPI restart, a confirmed hotel simulation and independent rejected flight, history, detail and an unsent transport draft. Failure and pending states use server-side fixture tests. No real customer reservation or monetary operation was exercised.
