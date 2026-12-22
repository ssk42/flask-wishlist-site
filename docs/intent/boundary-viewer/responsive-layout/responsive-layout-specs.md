# responsive-layout EARS Specifications

- [x] **VW-RSP-001**: When any viewer-facing page (items feed, dashboard, events, notifications, item submit/edit forms, my claims, my requests) is rendered at any viewport width, the system shall lay the page out so that no element extends beyond the layout viewport — the document's scroll width shall not exceed the viewport width.
- [x] **VW-RSP-002**: When an item card renders an item whose title is wider than the card, the system shall truncate the title with an ellipsis at the card's edge and shall not widen the card beyond its grid column at any viewport width.
- [x] **VW-RSP-003**: When an item card or modal renders an item image, the system shall contain the image within its card or dialog bounds at every viewport width.
- [x] **VW-RSP-004**: When the viewport is at most 768px wide, the system shall position the floating action button above the mobile tab bar including the device safe-area inset, and shall give page content bottom clearance at least equal to the tab bar's height, so the final card's actions are never covered.
- [x] **VW-RSP-005**: When the viewport is at most 768px wide, the system shall present item-card action controls with a tap target at least 44px tall, uniformly across claim states.
- [x] **VW-RSP-006**: When the items feed is rendered at a viewport at most 768px wide, the system shall render item cards without backdrop-filter compositing and shall load card images lazily with asynchronous decoding, so the page's compositing and image-decode load stays within what a mobile browser's renderer process can sustain.

- [x] **VW-RSP-007**: While the desktop sidebar is expanded on pointer hover and no dialog is open, when Escape is pressed, the system shall collapse the sidebar without moving keyboard focus and shall allow it to expand again after the pointer leaves and re-enters.

- [x] **VW-RSP-008**: When the current page has a link in the desktop sidebar or mobile tabs, the corresponding link shall be highlighted and expose `aria-current=page`. No link is marked when the current page is not in that navigation. The current label shall remain readable in both themes, and the marker shall not rely on text color alone.

- [x] **VW-RSP-009**: On desktop keyboard focus, the sidebar shall reveal its labels. Escape shall collapse the sidebar without changing focus, and leaving and returning with the keyboard shall reveal it again.

- [x] **VW-RSP-010**: When the icon font is unavailable, gift shortcut controls on All Gifts and the dashboard retain their visible icons and accessible action names. The floating Add shortcut exposes its action name rather than its visual plus sign.
