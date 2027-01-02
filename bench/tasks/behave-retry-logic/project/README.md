# hookrelay

Forwards webhooks to customer endpoints. Failed deliveries are retried with a growing delay.
If an endpoint answers with `Retry-After`, we wait at least as long as it asks (the header is in seconds, as in the HTTP spec).
