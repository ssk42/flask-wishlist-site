# Release the installed Wishlist offline page safely

The root worker script must remain reachable even when rolling back. Removing
its URL is not a safe rollback: [browsers can keep the already-installed
worker](https://web.dev/learn/pwa/update) if a worker file is deleted.

1. First release the dormant retirement worker at
   `/wishlist-offline-worker.js`. The app still registers the legacy
   static-scoped worker and never registers this new URL. Verify that the
   public retirement URL returns HTTP 200 with a JavaScript content type and
   the exact checked-in bytes. Both origin and edge must prohibit storing
   this script, and the public response must not be an aged cache hit. The
   root worker uses a content-derived validator, so equal-size builds with
   the same filesystem timestamp cannot share a validator. Other static
   assets retain their existing policy. If an intermediary overrides the
   no-store response, resolve that before activating the worker.
2. Record this release and its rollback images before activating the offline
   feature. The activation release will serve the real offline handler at the
   same root URL and register it from the app shell.
3. If needed, roll back to the verified retirement release through the normal
   Wishlist rollback procedure. Verify the independent public URL returns the
   dormant script again, and that a browser with the active registration
   updates to it. An open window may need to close and reopen before losing
   its controller. Do not delete the script URL as a substitute for rollback.

The retirement script replaces and unregisters only its own root registration.
It does not intercept requests, wipe caches, discard saved preferences or touch
the old static-scoped registration. The browser regression activates a worker
on this exact root URL and then exercises retirement through the running app.

## Check the public edge before switching stages

Once the cache-policy change is deployed, run the read-only verifier from a
checkout containing the exact checked release commit:

```sh
python3 scripts/verify-public-wishlist-worker.py --expected-main <FULL_CHECKED_SHA> --stage retirement
```

Use `--stage active` after the activation release, and `--stage retirement`
again after a rollback. The checker reads committed worker and registration
script bytes; checks the canonical public worker, current and stale
conditional validators, and CDN cache policy; then verifies the registration
script and unauthenticated login shell select the intended stage. It does not
change the CDN, log in, fetch gift records, or bypass the cache with a nonce.
A nonzero exit means the observed public route did not establish a safe
stage: resolve the mismatch before activating or declaring rollback complete.
This check does not replace the browser retirement regression or the ordinary
release gates.

If the origin sends the correct no-store policy but the public check still
reports a cache lifetime or a cache hit, inspect the matching Cloudflare Cache
Rules. Under the authorized release process, restrict any corrective rule to
the exact public hostname and worker path:

```text
(http.host eq "gifts.stevereitz.dev" and
 http.request.uri.path eq "/wishlist-offline-worker.js")
```

Set cache eligibility to bypass and retain the origin's browser cache headers.
Review rule order, since later matching cache rules can override earlier ones.
If an old cached object remains, purge only the canonical worker URL, not the
entire zone. Do not disable CDN security or change the cache policy for other
assets. A configuration change or purge receipt alone is not proof: run the
canonical public verifier again and require the expected stage before
proceeding. See Cloudflare's official
[Cache Rules settings](https://developers.cloudflare.com/cache/how-to/cache-rules/settings/),
[rule priority](https://developers.cloudflare.com/cache/how-to/cache-rules/order/),
[Edge and Browser Cache TTL](https://developers.cloudflare.com/cache/how-to/edge-browser-cache-ttl/),
and [single-file purge](https://developers.cloudflare.com/cache/how-to/purge-cache/purge-by-single-file/)
documentation.

If the edge challenges an automated request, the verifier stops without
reading the challenge body. That is an inconclusive public-stage check, not
proof of an application outage (the independent origin smoke may still be
healthy). Keep the rollout pending until the public shell can be verified
through normal authorized browsing. Do not weaken security or try to evade
the challenge.
