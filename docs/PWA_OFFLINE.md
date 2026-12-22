# Wishlist offline page

The installed website starts at the site root. Register the public worker
from that root, where WhiteNoise exposes it, rather than using the worker's
alias under `/static/`. A worker registered at the alias does not control the
Wishlist pages outside that directory. The root worker has a fresh filename
so an older, CDN-cached `sw.js` is never promoted to site-wide scope.

The root worker contains its own public, self-contained offline page. It
doesn't need to fetch a separate HTML asset to install, and it writes nothing
to Cache Storage. It tries the network for normal same-origin page navigation.
Live HTTP responses (including error and challenge responses) pass through
unchanged. If a GET navigation loses its connection, the worker can show the
public offline message. It does not cache sign-in pages, account content, or
gifts, and never handles API requests or form submissions. Use **Try again**
to reload the original address once the connection returns.

The browser regression denies the separate public HTML asset, loads a
synthetic signed-in list, interrupts the local connection, and verifies the
fallback, retry, and empty Cache Storage. A second test checks that the old
static-only registration and its legacy cache cannot supply the root fallback.

The signed-in Add and Edit regressions also exercise the real form POST with
the root worker in control and metadata paused on the local HTTP server.
They check that saving either before or after metadata arrives preserves the
manual description, price, and category, without writing to Cache Storage.

## Verify activation and retirement at the public URL

Before activating the root worker, record the expected active and retirement
checksums. After activation or rollback, the public `/wishlist-offline-worker.js`
must return HTTP 200, a JavaScript content type, and the exact expected bytes.
Check both the origin and the public endpoint. A successful application
deploy does not prove the browser's update request can see the new worker.

`updateViaCache: 'none'` tells the browser to revalidate the script; an
intermediary can still return the earlier bytes. In a browser with the old
worker installed, verify that a worker update actually sees the new version.
The rollback rehearsal should confirm the root registration retires once
the public endpoint serves the retirement script. If the public checksum
is stale or the path returns 404, stop and verify the serving cache policy.
Do not clear the user's storage or remove the worker URL as a workaround.

If a browser still shows an old controller after retirement, close all open
Wishlist tabs and installed windows, then reopen Wishlist. Retirement does not
clear site storage or the existing static-scoped worker.
