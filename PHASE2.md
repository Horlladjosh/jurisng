# Phase 2 security and UI notes

## Manual watcher checks

The dashboard reads public status. Manual scans can change watcher state and send notifications, so they are available only through authenticated POST requests to `/api/watcher/check`. Leave JURISNG_WATCHER_TOKEN empty to disable manual checks (503). To enable them, configure a high-entropy secret on the server and send it using the Authorization header with the Bearer scheme over HTTPS. Missing or incorrect credentials return 401. Keep the token out of URLs, browser storage, logs and source control. The existing separate watcher process is unchanged.

## Traffic limits

Search allows 60 requests per minute per client address. Feedback allows five attempts per ten minutes, including honeypot submissions. Authenticated manual scans share one slot per five minutes. A 429 response includes Retry-After in seconds. The lock and sliding windows are local to each process, reset on restart and retain up to 10,000 clients per scope. At capacity, expired entries are pruned before admitting new addresses. A reverse proxy must strip untrusted forwarding headers. Configure ASGI proxy trust only for known proxies. Multiple workers or replicas need a shared gateway limit for deployment-wide enforcement. Set request body limits there as well, since field validation follows JSON parsing.

## Browser and feedback handling

The dashboard and terms page use a fresh script nonce per response. Preserve the response header and HTML together. Do not cache and reuse nonce-bearing HTML across requests. Inline event handlers are disabled. The existing Tailwind runtime requires inline styles. Phosphor loads jsDelivr styles and fonts. The built-in FastAPI documentation pages keep their own script bootstrap and are excluded from this policy. Review their exposure before deployment.

Citations link only when one result matches the section and any recognized title and year. Ambiguous references, unresolved aliases and unmatched subsections may remain plain text. This links retrieved records and does not establish legal accuracy or legislative currency.

Feedback is saved locally and dispatched only to FEEDBACK_RECIPIENT_EMAIL. A provider failure leaves the saved record available for review. If both storage and delivery fail, the API returns 503. No migration is needed.

## Verification

Run the Python unittest suite with the project virtual environment and run `node --test tests/test_ui.cjs` for browser-independent JavaScript checks. Use temporary application state and disabled external services for local testing. Check mobile and desktop keyboard navigation, filtered library selections, feedback notices, focus restoration, and CDN rendering before release.
