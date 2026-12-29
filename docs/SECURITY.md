# Security and trust boundaries

The public default key was development material. Production rejects missing, short and known defaults, disables debug and refuses the Flask development entry point. Rotate any session key ever reused from a public example. Gitleaks found no credential match in the 12 original commits. This cannot prove that no key was exposed elsewhere.

## Controls

- Only the same-origin Next.js proxy is needed. No wildcard SocketIO or CORS. Use distinct, random SECRET_KEY, METRICS_TOKEN and ORIGIN_SECRET. The last value must match on the two servers. Require it on the backend. An invalid or missing required secret stops startup. Direct requests then receive 403 except health and readiness. Configure TRUSTED_PROXY_COUNT for the real path. Validate spoofed headers and rate-limit identity after hosting.
- Production cookies use Secure, HttpOnly and SameSite=Lax. Login clears prior session state. Mutations reject cross-site Fetch Metadata and non-JSON bodies. User-specific responses use private, no-store. Registration uses a unique constraint, password hashing and rollback on conflicts. Login uses a dummy hash on a missing user. Saved replay reads and deletes always scope by authenticated owner. Test with two different sessions.
- The API bounds input, validates session IDs, years, rounds, driver codes and chunk sizes. SQLAlchemy binds values. Never log credentials, request bodies or provider responses. Keep error traces access-controlled. Monitor error rates and abuse on expensive, chat and authentication endpoints. See [API limits](API_REFERENCE.md).
- React renders chat as text. Only bounded replay context fields go to a provider. Treat prompts and responses as untrusted. Never submit credentials. The optional provider can receive message text. Historical facts supported by the local guide do not require it.
- Browser CSP, frame restrictions, nosniff and referrer policy are configured in Next. Inline bootstrap scripts still require unsafe-inline. Development uses unsafe-eval. A nonce-based production policy remains a hardening opportunity.
- Deploy model bytes from a reviewed commit, verify the independent production digest and deny write access to the artifact directory. Never load pickle files from user input. Keep databases, backups, local scans and .env files out of Git.

## Verification and response

See [test commands](TESTING.md). Tests include isolation, malformed input, unsafe production configuration, hostile headers, limits, provider timeouts, corrupt cache and model tampering. Bandit initially reported a low-confidence timeout expression. The bounded numeric timeout is now explicit and covered by a provider test. The initial npm advisories were fixed with compatible lock changes. No security check was disabled for release.

On suspected compromise restrict traffic, rotate affected credentials at the provider, revoke affected sessions, inspect redacted logs, rebuild from a known-good commit, rerun verification and document the incident. Never paste live credentials into an issue. No external penetration test or hosted security validation was performed.

## Pillow ImageMath

Pillow is installed through the FastF1 plotting dependency chain. The Flask process disables the unused `PIL.ImageMath` and `PIL._imagingmath` modules to mitigate [CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). Startup fails if another import loaded either of those modules first. This protection applies to the running API and does not patch the installed wheel for unrelated Python processes.

The dependency audit reports this exception only for Pillow 13.0.0 and this advisory, with regression coverage for the import block and the audit decision. Check for a patched release before each dependency update. When the fixed wheel is available, upgrade and remove the exception.
