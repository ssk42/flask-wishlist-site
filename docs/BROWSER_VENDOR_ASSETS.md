# First-party browser dependencies

Wishlist serves its critical browser assets from versioned files under
`static/vendor/`, so the application can still support core gift actions when
its origin is reachable but the public CDN is not. This does not make the entire
site available offline. Google Fonts remain optional and can use the configured
CSS font fallbacks.

All CSS, JS and font bytes are copied unchanged from the public npm packages
listed in `static/vendor/manifest.json`. The bootstrap bundle also includes
Popper, whose upstream license is retained with the bundle. Each upstream
license travels with its assets. The repository's original three SRI pins
match the exact npm-distributed bytes; Bootstrap Icons CSS also has an SRI
pin. The icon stylesheet's relative WOFF/WOFF2 URLs resolve to sibling local
files. Source maps are not runtime dependencies and are not included.

To review an asset update, download the intended upstream version with the npm
package manager without running package scripts, review upstream changes and
licenses, and update its versioned paths, unchanged bytes, integrity attributes
and manifest together. For the pinned versions:

```sh
npm pack --ignore-scripts bootstrap@5.3.2 htmx.org@1.9.10 bootstrap-icons@1.11.3 @popperjs/core@2.11.8
python scripts/verify-browser-vendor-assets.py --packages .
```

The read-only verifier compares package hashes, metadata, original archive members, license copies and manifest integrity. It does not install or execute the packages. Run the local-asset unit test, the Quick View CSP browser regressions
(including first-party-only requests), and both icon fallback tests. Confirm
the normal deploy image-admission manifest includes the versioned local assets.
Serving assets from the application's origin permits the production script CSP
to stay same-origin only; do not loosen it to fix a missing asset.
