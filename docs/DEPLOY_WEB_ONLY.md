# Wishlist home server: web-only releases

Use this path for an approved main commit whose only runtime changes are reviewed CSS or Jinja templates, or the explicitly reviewed sidebar asset pair below. The normal [home-server deploy](DEPLOY_HOME_SERVER.md) covers app code, Python or OS dependencies, migrations, worker changes, and configuration. Don't use an image derivative to ship those changes.

## Before the rollout

1. Verify GitHub checks on the exact main commit you intend to serve. Record the current deployed commit, public CSS checksum, and the running web image ID for rollback.
2. Verify the established Compose project and authenticated host. The build context should be the clean Wishlist checkout on `main`. Confirm that the web container uses baked-in sources, not a bind mount over the files being released.
3. Generate the exact file list and before/after hashes, from a checkout with both commits:

   ```sh
   python3 scripts/plan-home-server-web-release.py "$DEPLOYED_COMMIT" "$CHECKED_MAIN_COMMIT"
   ```

   The planner only reads local Git. It allows modifications to existing regular CSS and HTML template files, ignores docs and tests, and refuses additions, deletions, mode changes, and any other diff. It does not verify CI, the remote branch, or the live server. Stop if someone else advances main or if the host checkout isn't clean. A modified Dockerfile, dependency file, Python file, migration, job, or startup command needs the full deploy. Other JavaScript changes do too, except for the dedicated check below.
4. Keep the current running image under an unused rollback tag. Test that the public CSS response still matches the old release.

## Paired sidebar asset release

For a reviewed sidebar-only commit that changes both `static/css/main.css` and `static/js/app-behaviors.js`, use the exact two-file plan:

```sh
python3 scripts/plan-home-server-web-release.py "$DEPLOYED_COMMIT" "$CHECKED_MAIN_COMMIT" --with-sidebar-behavior
```

The opt-in rejects any third serving file and rejects partial releases. Verify both original and new public asset hashes, keep both paths together in one release, and confirm directories and runtime configuration retain their previous permissions. Any other browser script or a mixture with Jinja files requires the normal full deploy.

## Build, verify, then switch the web service

A normal cached Compose build may reuse the existing OS and dependency layers. If it would replace them, stop before starting a new web container. For a presentation-only release, build a one-layer derivative from the verified rollback image instead:

- Build with network disabled and no base pull. The build context holds only a minimal Dockerfile and the allowed presentation files exported from the approved commit. Use one `COPY` into the exact `/app` destination, with the original owner and group. Do not send the server's environment or secrets to the build context.
- Verify that the new image preserves every installed layer, with exactly one additional file layer, and that the runtime config is identical. Compare the candidate file hashes to the bytes in the image before switching.
- In the established Compose project, recreate only `flask_app`, without dependencies or a second build. Wait for health, then check the loopback login status and the asset hashes. Compare the public CSS bytes to the expected checksum when CSS changed. Verify the running image and the unchanged worker, scheduler, database, cache, and tunnel container IDs.
- Fast-forward the source checkout only after the new image passes its checks. Keep the previous web image available for rollback. A template's source hash should be verified in the serving image; production gift data isn't needed as a smoke-test fixture.
- If running a reviewed shell helper over SSH, transfer and verify it as a file, then run it with separate stdin. Do not stream it directly into `bash -s`: a nested command can consume the remaining program and leave an apparently successful exit. Require an explicit release marker and independently verify the serving image and file hashes.

If the health, image, or asset check fails after switching, restore the previous image tag and recreate only `flask_app` again. Verify the original login and asset hashes before reporting rollback. Do not rerun a migration or restart Watchtower to fix a presentation-only rollout.

A derivative is a deliberately narrow release. At the next planned full build, rebuild from the repository Dockerfile and follow the full runbook; don't assume dependency changes were applied by the derivative.
