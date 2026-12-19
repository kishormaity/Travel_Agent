# K05 checkout security

Checkout is a separate approved action. The sandbox checks the returned URL against one exact HTTPS origin on the reserved .invalid domain and a single restricted path segment. It never constructs a destination from an offer ID. Ports, credentials, extra hosts, query strings, fragments, path traversal, encoded redirects, backslashes and unapproved schemes fail. The validator performs no navigation or redirect following. No real origin is permitted.

The itinerary displays Booking unavailable. No payment controls, actual checkout links or customer data entry are provided. K1 collects no card, banking, OTP, CVV or passport data. A later integration must verify the provider response, reference and owner binding, enforce approved destinations and redirect policies, keep sensitive URLs out of logs and use provider-hosted collection. A browser return is never confirmation.
