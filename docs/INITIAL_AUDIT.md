# Initial audit • 16 December 2026

The supplied Downloads folder had no Git metadata. A separate clean clone of Nikhil1869/F1 at 40082482eb69a4b43d184190bf4ba167a1dcf86b was used. Remote HEAD feature/strategy-radar-async contains main (7 commits ahead) and ml-and-ui-updates (2 ahead), verified by git rev-list --left-right --count. The 12-commit history had 88 tracked files, no Actions workflows and no Gitleaks matches. No local credentials, generated session caches or SQLite data are part of the import. The newer supplied 1.2.0 release candidate (RC) was compared separately. Line references below are pre-fix. Status at discovery is open unless marked RC. See RELEASE_READINESS.md for dispositions.

| ID / severity | File / reproduction | Expected → observed and cause | Repair / regression gate |
|---|---|---|---|
| A01 critical | upstream app.py 32–89, config.py 41, start without secrets | secure startup → public fallback, debug server, wildcard SocketIO, unconditional prewarm | RC factory, remove unused sockets, gate debug and prewarm, reject weak keys, startup tests |
| A02 high | upstream app.py 35, models.py 1–40, recreate service | durable accounts → local SQLite tied to host | require PostgreSQL and migration, restart, restore and ownership test |
| A03 high | upstream backfill.py imports, run script | usable history → missing SeasonResult | retire stale script, exercise replacement history pipeline |
| A04 high | RC services/client_ip.py 25–40, require proxy without key | deny direct callers → guard switches off | reject invalid configuration and test probes |
| A05 high | RC routes/auth_routes.py 40–142, JSON array, parallel duplicate registrations | 4xx/409 → .get on list or unhandled uniqueness conflict | validate shape, rollback race, test malformed and parallel writes |
| A06 high | RC routes/replay_routes.py 410 onward, play 2023 Bahrain to finish and 2024 China from start | classified finish and lap one → distance estimate led by TSU and sparse initial lap 2 | separate timing from estimates, verify real and synthetic gaps |
| A07 medium | RC frontend/src/app/replay/page.jsx selection and fetch loop, leave during load | release network and animation → stale token only for some requests | abort on navigation, recovery and playback tests |
| A08 medium | RC routes/radar_routes.py 63–190, missing wet samples | unavailable → synthetic midpoint | nullable metrics, sparse cohort tests |
| A09 medium | RC frontend/src/app/telemetry/page.jsx charts, change selection | coherent traces → independently hovered plots and stale selections | shared cursor, cancellation and selection tests |
| A10 medium | RC routes/chat_routes.py 60–110, unset provider key | sourced answers → generic fallback | local questions with attribution, failure tests |
| A11 high | RC .github/workflows/ci.yml 1–90, push candidate | gates → branch omitted and no PostgreSQL integration | expand triggers, scans, report artifacts and hosted run |
| A12 high | RC render.yaml, deploy defaults | durable service → ephemeral demo, resource limit unknown | measure cold loads, configure migration and resource gate, verify hosts before launch |
| A13 medium | RC frontend/package-lock.json, npm audit | clean → semver moderate, minimatch low | compatible lock updates, clean install and repeat audit |
| A14 medium | RC routes/replay_routes.py cache loader and response, corrupt file or repeat chunk | cache miss or fast warm response → unchecked structure and repeated encoding | validate and benchmark bounded reuse |
| A15 medium | RC ml artifact registry, replace artifact and adjacent metadata | trusted model only → adjacent digest alone cannot establish provenance | independent release pin and tamper test |
| A16 medium | RC routes/chat_routes.py 102, Bandit B113 | bounded provider call → scanner flagged timeout expression | inspect effective timeout, verify provider timeout test |
| A17 medium | RC frontend/src/app/page.jsx, fantasy and replay screens, open dashboard and build team | visible source context and constraints → limited teaching, budget and recovery affordances | interactive data example, scoring and keyboard journeys |
| A18 high | RC app.py CLI and scripts/verify_live.py CLI, run smoke with an interactive terminal and no F1 credentials | unattended checks → FastF1 requested email on fallback | provide a noninteractive CLI stream, assert no prompts and repeat smoke |
| A19 high | first branch build frontend/src/app/fantasy/page.jsx 21, enable budget with a real driver pool | spend display → ReferenceError because metadata read before initialization | initialize state before deriving costs. Reproduced with the new budget test, now passes in Vitest and Chromium at 820 px |

Historical RC reports describe their own runs. They do not verify this Git branch or a public deployment.
