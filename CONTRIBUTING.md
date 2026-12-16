# Contributing

Start with [Windows setup](README.md#run-on-windows). Inspect git status before editing and keep the default branch unchanged. Use a focused feature branch and describe the reproduced failure, expected behavior and test evidence. Include a regression test for fixes. Keep external-provider tests opt-in.

Run [the local gates](docs/TESTING.md), inspect git diff --cached and git diff --cached --check, then run Gitleaks with redaction on staged changes. Never commit .env files, API keys, login cookies, caches, user databases or raw provider captures. Preserve F1DB attribution. Changes to race calculations need a documented comparison group and examples covering missing data. Changes to model artifacts require a chronological evaluation, digest review and production pin update.

Review hosted checks at the exact commit. A passing test suite does not authorize a merge, a purchase or a public deployment.
