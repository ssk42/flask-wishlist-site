# Wishlist offline page

The installed website starts at the site root. Register the public worker
from that root, where WhiteNoise exposes it, rather than using the worker's
alias under `/static/`. A worker registered at the alias does not control the
Wishlist pages outside that directory. The root worker has a fresh filename
and separate static cache so an older, CDN-cached `sw.js` is never promoted
to site-wide scope.

Once its public assets are installed, the worker can take control of the open page. It tries the network for normal same-origin page navigation. If a
GET navigation loses its connection, it can show a public offline message.
It does not cache sign-in pages, account content, or gifts, and never
handles API requests or form submissions. Use **Try again** to reload the
original address once the connection returns.

The browser regression loads a synthetic signed-in list, interrupts the
local server connection, and verifies the fallback, retry, and static-only
cache contents. A second regression checks an upgrade from the old static-only
registration with its older cached fallback still present.
