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
