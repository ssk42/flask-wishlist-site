# item-claiming LLD

## Core Concept
The item-claiming segment allows users (gift givers) to claim items from other users' wishlists to avoid duplicate gifts. It implements "surprise protection," ensuring that item owners cannot see who has claimed or purchased their own items. The segment also provides a "My Claims" view where users can track the items they've claimed or purchased for others, organized by recipient.

## Data Models
- **Item**:
  - `status`: String representing the state of the item (e.g., 'Available', 'Claimed', 'Purchased').
  - `user_id`: The ID of the user who owns the item.
  - `last_updated_by_id`: The ID of the user who most recently updated the item, which effectively acts as the "claimer" ID when an item's status transitions to 'Claimed'.
- **User**:
  - Contains information about the claimer or the item owner.

## Components
- **Claim Action (`claim_item`)**: Endpoint that allows a user to mark an 'Available' item as 'Claimed'. It updates `status` and `last_updated_by_id`.
- **Unclaim Action (`unclaim_item`)**: Endpoint that allows the user who claimed an item to revert its status back to 'Available'.
- **My Claims Page (`my_claims`)**: A dashboard for gift givers showing all items they have claimed or purchased. Groups the items by the item owner (recipient).
- **Navbar Badge**: Displays the count of currently claimed (but not yet purchased) items for the logged-in user.
- **Dashboard Widget**: Displays claimed and purchased counts when the user has active claims.

## Claim Summary Queries

The navbar, dashboard, and My Claims use the same claim population: items with
`last_updated_by_id` equal to the viewer, `user_id` different from the viewer,
and `archived_at` null. Only `Claimed` and `Purchased` contribute to the respective
counts. Missing groups yield integer zero; split contributions remain separate.

A shared query helper returns both counts with one grouped aggregate. Its result
is reused for that viewer within the request. My Claims seeds the same request
summary from its complete, unpaginated item collection, avoiding another count
query. Filtered item lists must not seed this summary because the badge describes
all of the viewer's active claims. Request reuse is keyed by viewer ID and is
populated after route mutations; if a caller mutates claims after reading the
summary, it must invalidate that request entry before rendering again.

The dashboard's existing per-user 60-second response cache retains its existing
lifetime. On a cache miss, its widget and navbar consume the same summary. The
request summary itself is never saved in cookies or a cross-request cache.

My Claims loads collection relationships in batches and scalar owners/authors
alongside their parent rows. Collection loading preserves recipient grouping,
item ordering, and the separate split-contribution list.

## Browser Delivery of HTMX Actions

Claim and unclaim controls are HTMX actions rendered by the base template on
every page. For those controls to work, the browser must actually load the
HTMX library and attach the session's CSRF token to each HTMX request. The
production Content-Security-Policy permits scripts only from the application's
own origin, with no inline script. The base template loads version-pinned,
first-party copies of Bootstrap CSS and bundle JS, HTMX, and Bootstrap Icons
(with its relative font files). It retains subresource-integrity hashes on
the CSS and JS; the exact upstream assets, license files and hashes travel
with the application. The icon font responses use the standard `font/woff` and
`font/woff2` media types on every supported server, independent of the host
MIME registry (including minimal Linux images and registry resets after startup).
The application sets these standard types on its own static responses rather
than altering the process-wide MIME registry. The anonymous public release
check verifies the committed asset bytes, media types, integrity attributes
and production policy before declaring the first-party delivery rollout complete.
The same response contract is verified using the network-disabled synthetic
production startup probe in each checked image, before migration or service
replacement. The helper itself is included in the exact image source manifest. The site can use the existing optional Google Fonts
when those are available, but core gift actions do not depend on access to
a third-party static asset host while the application origin is reachable.
An external static script reads the
CSRF token from a `csrf-token` meta element in the page head and registers the
`htmx:configRequest` listener that sets the `X-CSRFToken` header. No part of
this wiring relies on inline script or on a script origin the policy does not
allow.

The CSP exists only in `ProductionConfig`; the testing configuration serves
no policy and the Flask test client does not enforce one, so divergence
between the template's script origins and the production policy is invisible
to ordinary request/response tests. The regression tests for this contract
therefore read the production policy directly and check every external
script origin the base template renders against its script-src allowlist.

## No Inline Script in Templates

The same policy allows no inline script, so any behavior a template carries
as an inline `<script>` block, an inline event-handler attribute, or a
`javascript:` URL is silently dead in production while working in every
other environment. Templates therefore carry no executable inline code at
all: every behavior lives in an external static script under `static/js/`,
wired through `addEventListener`, with per-instance values (URLs, amounts,
confirmation messages) passed as `data-*` attributes instead of interpolated
handler code. This is specified by GIV-CLM-021.

Cross-page micro-behaviors that must also work inside HTMX-swapped partials —
submit confirmation gates and saving-state button swaps, split quick-amount
buttons, broken-image fallbacks, history-back links — are document-level
delegated listeners in `static/js/app-behaviors.js`, loaded by the base
template. Feature behaviors live with their pages: the item form's metadata
autofill (`item-form.js`), notification mark-read (`notifications.js`), the
items list's collapse tracking (`items-list.js`), and service-worker
registration (`sw-register.js`, its URL passed as a data attribute on the
script tag). HTMX's own `hx-on` attributes are evaluated by the library
rather than parsed as inline script and are outside this rule.

Because only `ProductionConfig` serves the policy, a regression test scans
every template file for inline script blocks, inline handler attributes,
and `javascript:` URLs rather than relying on rendered-page checks.

## Card Geometry Stability

Claim and unclaim are HTMX swaps: the server returns a freshly rendered
card and the browser replaces the old card in place. For that swap to leave
the surrounding grid undisturbed, the card's rendered height must not depend
on its claim state. Two parts of the full item card (`partials/_item_card.html`)
previously varied with status: the "Claimed by" attribution line existed
only while an item was Claimed, and the claimed-by-the-viewer action block
stacked its two controls vertically while the available state used a single
row of pills, roughly doubling the action area's height.

The card therefore reserves both slots in every state. The attribution line
renders for every viewer who does not own the item — populated while the
item is Claimed, empty otherwise — as a single line that never wraps. The
action area is one row in every state (available, splitting, claimed by the
viewer, claimed by another user, and the owner's own controls) and carries
a minimum height (`item-card-actions`) equal to the tallest single-row
variant, so the row's height is constant. Within that row, the state's
controls sit in a non-wrapping flex group (`item-card-action-group`) whose
controls take equal flex slots: a control's label truncates with an
ellipsis rather than wrapping, because the states' labels differ in length
("Update Status" is wider than "Claim") and a label wrapped to a second
line inside its pill grows the row exactly as a stacked block would. The
status badge shown when another user has claimed the item likewise never
wraps. The price and "as of" date line never wraps, so its height is
constant at any column width. Together these keep a card's height
identical before and after a claim or unclaim swap, at any column width.
This is specified by GIV-CLM-020.

The dashboard card (`partials/_dashboard_item_card.html`) does not need the
same treatment: every one of its states renders a single row of same-height
pill or badge elements and it has no attribution line, so its swaps already
preserve height. The split-progress block shown while an item is Splitting
is content, not part of the action area; entering or leaving Splitting
happens through the split flow, not through a claim swap.

## Card Link Region

An item's link is where a giver goes to buy the gift, so the card treats
the whole image-and-content region — everything above the actions footer —
as that link's click target whenever the item has a link. The region is a
positioned wrapper around the image and content sections, and a
`stretched-link` anchor to the item URL inside it stretches its click area
over the wrapper and nothing beyond it: the footer (Claim, Split, quick
view, comments) sits outside the wrapper and keeps its own behavior. The
one interactive control inside the region, the price-refresh button, is
positioned above the stretched link's overlay so its click still submits
its own form instead of following the link. An item with no link renders
no stretched link and its region stays inert. The dashboard card applies
the same pattern to its header-and-title region; it contains no
interactive controls above its footer, so nothing needs lifting there.
Keyboard focus on the stretched link outlines the whole linked region.
Enter opens the item URL in a new tab. The footer's external-link icon
remains an explicit, focusable path to the same URL. This is specified
by GIV-CLM-022.

## Decisions & Alternatives
| Decision | Alternative Considered | Rationale |
|----------|------------------------|-----------|
| Request-local grouped claim summary | Separate counts for each consumer; cross-request count cache | One aggregate serves both statuses without adding stale data or cache invalidation across requests. Complete My Claims results can supply the same values. |
| **[inferred]** Using `last_updated_by_id` to track the claimer instead of a dedicated `claimed_by_id` field. | Creating a specific `claimed_by_id` foreign key. | Reusing the audit field simplifies the schema, though it couples audit history with business logic (claiming). |
| **[inferred]** Returning HTMX partials for claim/unclaim when requested via `HX-Request`. | Always redirecting back to the previous page. | HTMX provides a smoother, SPA-like user experience without full page reloads. |
| **[inferred]** Hiding claims from the item owner ("surprise protection"). | Showing all claims to everyone. | Essential for a wishlist application so the recipient's gift is not ruined. |
| Deliver the pinned Bootstrap, HTMX and icon assets from versioned paths under `/static/vendor`; wire the CSRF header through a static script. | Depend on one external CDN for all core interaction libraries; add another CDN fallback or inline script; bundle a new JavaScript toolchain. | An otherwise reachable app must still support the user's claim and Quick View actions when a third-party host cannot be reached. Exact upstream bytes and SRI preserve behavior without introducing a build pipeline or a broader script policy. |
| Geometry-neutral claim swaps: reserve the attribution line in all non-owner states, keep the action area to a single row in every state, and floor the action area's height at the tallest single-row variant. | Leave the claimed state's stacked action block and status-only attribution line in place; or fix the whole card to one constant height. | The stacked block and conditional line change card height on every claim/unclaim swap and reflow the grid the user is looking at. A fixed whole-card height fights the grid's row equalization (`h-100`) and wastes vertical space on short cards. Reserving the two state-dependent slots keeps every state's footprint identical with no visual redesign. |
| Equal-slot non-wrapping action group: the state's controls share the row as equal flex slots and their labels truncate instead of wrapping. | Natural-width pills in a single row. | Natural widths leave the row's height at the mercy of label length: in a narrow column the wider claimed-state labels wrap to a second line inside the pill, growing the action area — and the card — on the swap. Equal slots with truncation make the row's geometry a function of the card, not of the state's wording. |
| Clickable card link region via a `stretched-link` anchor scoped to a positioned wrapper around the image-and-content region, with the price-refresh control lifted above the overlay. | Wrap the region in a single anchor element; or delegate a click handler for the region in a static script. | A wrapping anchor cannot contain the price-refresh form — interactive content nested in an anchor is invalid and its clicks race the navigation. A scripted click target is not a real link: no open-in-new-tab gestures, no URL preview, and no keyboard reachability of its own. The stretched link keeps genuine anchor semantics while the wrapper scopes its reach to exactly the region above the footer. |
| All template behavior externalized to static scripts with data-* wiring and document-level delegated listeners. | Add `'unsafe-inline'` or per-response nonces to the production script-src; or leave rarely-clicked handlers inline. | The policy's strictness is deliberate — it is what turned the HTMX outage into a visible failure instead of a silent one — and nonces add plumbing to every response for a handful of handlers. Delegation keeps each behavior defined once, in a file the template scan and code review can see, rather than repeated as attributes across partials, and it keeps working when HTMX swaps a partial in. |

## Open Questions
- **[inferred]** Bug/Quirk: If another user edits an item (e.g., changes price) while it's claimed, `last_updated_by_id` might be overwritten, potentially re-assigning or losing the "claimer" record? The codebase seems to rely heavily on `last_updated_by_id` for ownership of the claim.
- **[inferred]** TODO marker about sending notifications to other contributors. Are notifications fully integrated into the claim workflow?

## Request Summary Consistency

Changes to status, archive state, deletion, owner, or last updater after a summary
read invalidate affected viewer summaries before reuse. Complete My Claims
results seed both counts, including zeros for an empty collection, after pending
ORM writes are flushed. Seeding replaces earlier request values.

## ORM Requirement Traceability

Claim-summary behavior is specified by GIV-CLM-009 and GIV-CLM-012 through GIV-CLM-017 in [the item-claiming requirements](item-claiming/item-claiming-specs.md).

Completed split items count once as Purchased for their organizer when they meet
the summary predicate; contribution rows never add counts. Rollback and bulk
writes affecting the summary invalidate request reuse, including old and new
viewers after reassignment. HTMX card responses retain their existing scope;
sidebar badges update on a later full render under its response cache policy.
