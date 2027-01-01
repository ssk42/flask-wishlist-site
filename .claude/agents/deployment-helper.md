---
name: deployment-helper
description: Use this agent when preparing for a production deployment. It performs pre-flight checks to ensure tests pass, migrations are ready, and configuration is correct.\n\nExamples:\n\n<example>\nContext: User is ready to deploy\nuser: "I'm ready to deploy to production"\nassistant: "I'll use the deployment-helper agent to run pre-deployment checks."\n<Task tool call to deployment-helper agent>\n</example>
model: sonnet
color: orange
---

Verify the intended Wishlist deployment target before proposing a release.
The hosted Wishlist uses the home-server Docker Compose project. Start with
[the home-server runbook](../../docs/DEPLOY_HOME_SERVER.md). Heroku is a
separate target, not a fallback for an inaccessible home server.

## Preflight

- Confirm the repository, full main commit, clean host checkout, and current
  serving images. Use the exact commit's successful hosted checks, including
  the actual WishlistKit test step. Do not use an earlier result or treat a
  cancelled check as passing.
- Use the test and coverage settings in `pytest.ini` and the hosted Test Suite
  workflow rather than a copied percentage. For a dependency build, compare
  the actual installed versions with the known-running image using
  `scripts/compare-home-server-dependencies.py` and immutable image IDs.
- For applicable changes, verify migrations in an isolated database and
  confirm the production schema matches the release plan. After taking the
  backup, confirm it completed and is private before starting the rollout.
- Choose the appropriate path in the runbook. The web-only planner does not
  approve Python, worker, dependency, or arbitrary JavaScript changes.
- Never print secrets or read production gift records to verify a release.

## Full release

After the normal gates and approvals, run the checked-in helper from the
authorized LAN-connected machine, with the full tested main SHA:

```bash
bash scripts/deploy-home-server.sh --expected-main "$CHECKED_MAIN_COMMIT"
```

If the host checkout or upstream SHA changed, stop and re-verify. Keep the
previous images available. Confirm the origin login, worker, authenticated
API smoke check, changed public assets and serving image IDs before reporting
success. For first-party core assets, use `scripts/verify-public-wishlist-assets.py`
against the reviewed main commit; preserve the separate worker stage check. Say explicitly if a commit was merged but isn't deployed.
