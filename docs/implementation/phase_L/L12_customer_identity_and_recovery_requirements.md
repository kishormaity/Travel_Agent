# L12 customer identity and recovery requirements

## Current boundary

The visitor dependency checks the signed bearer. PostgreSQL verifies live ownership, revocation and session expiry while locking the session and associated saved trip. Detail requests constrain both the trip and offer ID. A different owner or trip cannot obtain the record. Approval and consumption check the current saved revision. History retains previous decisions as read-only evidence. No token, booking reference, phone or email recovery route was added.

The current session lifetime defaults to one hour, subject to configuration. Revocation or expiry ends access. The bearer is in memory in the current tab. A reload, closed tab or lost token can leave the history inaccessible. Backend restart recovery depends on the same signing configuration, surviving database, valid token and live session. Database restarts preserve committed rows. Neither restart extends expiry.

Ordinary trip cleanup and session deletion leave the independent ledger intact. Live access still requires the original saved trip, so deletion can leave inaccessible evidence. The application provides no anonymous recovery bypass. A copied bearer could authorize another holder within the current session.

## Before valuable travel

Decide durable customer identity and account recovery separately. Require verified enrollment, phishing-resistant reauthentication for sensitive actions, owner and delegate rules, revocation, recovery review, privacy controls, retention and deletion decisions, encrypted identifiers and audited support. Validate data minimization, consent, incident response, and payment and supplier boundaries. No identity service or account migration introduced.
