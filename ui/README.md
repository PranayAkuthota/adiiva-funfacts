# Reviewer UI

[Open the demo](https://adiiva-funfacts.onrender.com) or [start FastAPI locally](../README.md#run-locally). FastAPI serves [index.html](index.html) at `/`. The page uses same-origin API calls and needs no frontend build.

1. In **Reader simulator**, fetch `octupus` twice. Cards follow server ranking. The reader ID stays in session storage. **New reader** starts a different history.
2. Try `Mercury` with sense `element`. The default safety tier is strict. Changing filters keeps the same reader history.
3. Open **Audit** to inspect the evidence, model decisions and any takedown history. **Pull (Takedown)** requires a reason and confirmation. It removes that fact for everyone on the instance. Prefer local testing.
4. **Generate** spends provider quota. It shows kept and rejected candidates, checks, evidence and the number newly inserted. This panel is for reviewers.

The telemetry bar distinguishes the latest handler duration from rolling server p99. Use **Optional admin access** only if your server requires `ADMIN_TOKEN` for generation and pulls.
