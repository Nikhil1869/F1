# Deployment and recovery

## Current authorization

Public deployment is explicitly on hold with a $0 spending limit. No services, database, DNS or production secrets have been provisioned. No production URLs or deployed commit exist. GitHub branch CI is separate from hosting. Keep Vercel Git deployments and Render deployments disconnected while the hold is in effect.

## Sizing decision, checked 16 December 2026

[Render's blueprint reference](https://render.com/docs/blueprint-spec) lists 0.1 CPU and 512 MB on free web instances. [Free instances](https://render.com/docs/free) sleep after 15 idle minutes, have disposable filesystems and free PostgreSQL expires after 30 days. The repository blueprint is an unapplied preview template with automatic deploys off, accounts disabled and one worker. Applying it can still create a service. It is unsuitable as the durable production stack.

The Italian GP import took 205 s. Windows reported about 724 MiB of private committed bytes after processing, a different measure from resident Linux container memory. A 512 MB production budget has not been demonstrated. A future trial should measure a single 2 GB / 1 CPU instance (1c-2g, [listed at $25 per month](https://render.com/pricing)) with an independently priced, backed-up managed PostgreSQL service. This requires explicit new authorization. Validate peak memory, backup costs, retention and billing limits before creation.

[Vercel Hobby](https://vercel.com/docs/plans/hobby) is for personal, non-commercial use. Its [external rewrite timeout](https://vercel.com/docs/limits) is 120 s. The local proxy setting does not extend it. Render's [HTTP limit](https://render.com/articles/why-does-my-render-app-time-out-after-30-seconds) is longer. Gunicorn timeout is set to 120 s. Use 202 and bounded polling for expensive jobs. Validate all synchronous paths below the proxy limit before launch.

## After a future authorization

1. Verify the exact feature SHA, hosted checks and provider access. Restrict automatic deployments. No default branch changes are needed. Create a staging database in the backend region with encrypted connectivity, restricted access and automatic backups. Set DATABASE_URL in the backend dashboard. Do not commit or transmit credentials.
2. Use the Render Python service at repository root. Set APP_ENV=production, SECRET_KEY and METRICS_TOKEN to independent generated secrets, ORIGIN_SECRET to a separate shared secret, REQUIRE_ORIGIN_SECRET=true, TRUSTED_PROXY_COUNT=1, ACCOUNTS_ENABLED=true and PREWARM_ON_START=false. Use one process with the bounded job settings in render.yaml. Set a reviewed F1LAB_MODEL_SHA256 if updating the packaged model. Keep LLM_API_KEY optional.
3. Build with `python -m pip install -r requirements.txt`. In an isolated release step run `python -m alembic upgrade head` and `python -m alembic check`. Start `gunicorn -c gunicorn.conf.py app:app`. Require /health and /ready HTTP 200. Startup never creates production tables. Confirm direct non-probe access is forbidden.
4. Configure the Vercel Next.js project root as frontend, Node 24, install npm ci and build npm run build. Set BACKEND_URL to the verified HTTPS API origin at build time and ORIGIN_SECRET to the same secret at runtime. Never use a public variable for credentials.
5. Check the website's /api/version for the expected commit and viaTrustedProxy=true. Test sign-in, save/list/delete ownership, sign-out, fresh login after restart, all critical journeys, a cold and warm race and a deliberately unavailable provider. Confirm Secure and HttpOnly cookies, no data leakage and consistent classification. The production smoke suite needs E2E_BASE_URL set to the authorized site and `npm.cmd --prefix frontend run test:public`. Archive redacted results. Only publish after all gates and release permission.

## Monitoring

Poll /health for process life and /ready for cache, queue and schema access. Review structured request IDs, status, duration, provider failures, job timeouts, cache hits, RSS and client errors. Access /api/metrics via the trusted proxy with its bearer token from secure tooling. Avoid logging request headers. Alert on repeated failed readiness, any data integrity issue, sustained 5xx, queue saturation or memory over 80% of the tested plan. This is an operating target. No hosted alert delivery is enabled.

## Recovery

- Roll back frontend and backend to the same known-good SHA in provider history. Confirm model hash and proxy settings, rebuild frontend if BACKEND_URL changed, then repeat health and browser checks.
- Before schema changes take an encrypted provider snapshot and logical export using pg_dump in custom format. Restore to a separate empty database with pg_restore, check Alembic revision and record counts, test ownership and switch DATABASE_URL only after verification. Keep the original database until sign-off. The initial downgrade refuses nonempty account data. Prefer forward corrections to destructive schema changes.
- Local drill used a stopped PostgreSQL 17.12 cluster copied to an isolated directory, a restart on 55439 and a separate restore on 55440. Both recovered the same synthetic user and saved event through a fresh API process. Physical copies require the same engine version and a clean shutdown. The drill does not validate provider snapshots.
- After a worker restart let users retry abandoned jobs. Rebuild only corrupted cache entries. If the provider fails, maintain unavailable states and stop unnecessary retries. Restore a known trusted model version for model failures. For credential compromise follow [Security](SECURITY.md).
