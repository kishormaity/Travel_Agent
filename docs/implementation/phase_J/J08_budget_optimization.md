# J08 budget optimization

## Reconciliation

Trip extraction retains the existing party flight calculation and dated room coverage rules. app/services/trip_planning.py reconciles the selected stays, flight categories, local transport, meals, admission and incidentals. Decimal totals round half up to cents. Only same-currency evidence enters the subtotal. No implicit FX conversions.

Comprehensive local costs replace the estimate. Complete group ticket prices including fees replace the entry estimate once per city, name and visit date. Partial ticket prices or an explicit ticket request without evidence keep the verdict unknown. Route identities include endpoints, date, offer and exclusion flags. Distinct mandatory intercity legs add cost. Optional charges and refundable deposits are listed separately. Extra expenses support the literal pattern "extra expense INR 120". Existing modeled allowances remain estimates.

Unverified flight or hotel fees, validity and material accommodation unknowns prevent a complete verdict. A partial plan can already exceed the ceiling on known costs alone. Report that conflict separately and show lower lodging quotes where available. The savings comparison excludes changes in transport. No guarantee of a cheaper feasible whole itinerary. Selection uses a bounded shortlist without combinatorial flight replacement, repricing or repeated external searches. Unstructured or missing provider components still need confirmation.
