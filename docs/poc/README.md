# Kiro Web PoC evidence

Status: **NOT RUN.** No real Kiro Web PoC has been executed, so there is no
`kiro-web-poc.json` here and `poc_verified` can never be true. Until a PoC
passes, `kiro_web_github` may only be used against disposable private
repositories listed in `poc_repos`, never against `rambolanbohu-bot/agent-relay`.

Evidence is produced by `experimental/kiro-poc/poc_record.py` from results an
operator observed on a real, disposable, private test repository. The file is
honoured only when its SHA-256 is written into `executors.json`
(`poc_evidence_sha256`) and every required check is `passed: true`
(see `executors/policy.py`).
