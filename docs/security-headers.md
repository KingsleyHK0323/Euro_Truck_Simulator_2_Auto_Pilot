# Security response headers

This is an unconfigured specification for a future hosting service. None of the response headers below has been enabled or verified by this document. The hosting provider and domain remain undecided.

The future hosting service should send the following HTTP response headers:

- Content-Security-Policy: frame-ancestors 'none'
- X-Frame-Options: DENY
- X-Content-Type-Options: nosniff
- Referrer-Policy: strict-origin-when-cross-origin
- Permissions-Policy: camera=(), microphone=(), geolocation=()

The CSP response header above adds only the frame-ancestors restriction; it does not repeat the directives in the page meta tag. A full CSP response header can apply before HTML parsing. When both a CSP header and a meta policy are present, browsers enforce both, so their restrictions must be compatible. A meta policy cannot supply frame-ancestors or CSP reporting directives.

Configure HTTP Strict Transport Security (HSTS) only after HTTPS is verified for the new host and its rollout is assessed. Do not enable includeSubDomains or preload by default.

Configure CSP reporting only after a controlled receiving endpoint is selected and rate limits, data minimization, retention, and privacy are considered. Reporting requires suitable HTTP response headers; do not configure or claim an endpoint before it is selected.

Verify the actual response headers and rendered pages after migration, including the CSP position, stylesheet loading, and browser behavior.

<!-- Edited by: OpenAI-Codex_Responsible: Website -->
<!-- Edited by: OpenAI-Codex_csp_review -->
