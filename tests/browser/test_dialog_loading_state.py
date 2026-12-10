"""Delayed gift details never show or submit actions for a previous gift."""

import re

import pytest
from playwright.sync_api import expect


@pytest.fixture
def gifts_page(page, live_server, browser_app):
    from models import Item, User, db

    with browser_app.app_context():
        owner = User(name="Fixture owner", email="dialog-race-owner@example.invalid")
        viewer = User(name="Fixture viewer", email="dialog-race-viewer@example.invalid")
        db.session.add_all([owner, viewer])
        db.session.flush()
        first = Item(description="First fixture gift", price=50, user_id=owner.id)
        second = Item(description="Second fixture gift", price=75, user_id=owner.id)
        db.session.add_all([first, second])
        db.session.commit()
        item_ids = (first.id, second.id)

    page.goto(f"{live_server}/login?next=/items")
    name = page.get_by_label("Your name")
    name.fill("Fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(live_server + "/items")
    return item_ids


def _trigger(page, item_id, modal_id="splitModal"):
    return page.locator(f'#item-card-{item_id} button[data-bs-target="#{modal_id}"]')


def _dismiss(page, dialog):
    expect(dialog).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)


def test_opening_second_split_does_not_offer_first_gifts_form(page, live_server, gifts_page):
    first, second = gifts_page
    dialog = page.get_by_role("dialog", name="Split gift")
    first_name = dialog.get_by_role("heading", name="First fixture gift")
    second_name = dialog.get_by_role("heading", name="Second fixture gift")
    _trigger(page, first).click()
    expect(first_name).to_be_visible()
    expect(dialog.locator("form")).to_have_count(1)
    _dismiss(page, dialog)

    pending = []
    url = f"{live_server}/items/{second}/split-modal"
    page.route(url, lambda route: pending.append(route))
    with page.expect_request(url):
        _trigger(page, second).click()

    expect(dialog.locator("form")).to_have_count(0)
    expect(first_name).to_have_count(0)
    expect(dialog.get_by_role("status")).to_contain_text("Loading")
    pending[0].continue_()
    expect(second_name).to_be_visible()
    expect(dialog.get_by_role("button", name="Start Split")).to_be_enabled()


def test_late_first_quick_view_cannot_overwrite_second_gift(page, live_server, gifts_page):
    first, second = gifts_page
    dialog = page.get_by_role("dialog", name="Gift quick view")
    first_name = dialog.get_by_role("heading", name="First fixture gift")
    second_name = dialog.get_by_role("heading", name="Second fixture gift")

    page.evaluate("""() => {
        window.completedGiftLoads = [];
        document.addEventListener('htmx:afterRequest', (event) => {
            const path = event.detail.pathInfo?.requestPath?.split('?')[0];
            if (path?.endsWith('/modal')) window.completedGiftLoads.push(path);
        });
    }""")
    pending = []
    path = f"/items/{first}/modal"
    url = re.compile(rf"^{re.escape(live_server + path)}(?:\?.*)?$")
    page.route(url, lambda route: pending.append(route))
    with page.expect_request(url):
        _trigger(page, first, "quickViewModal").click()
    expect(dialog.get_by_role("status")).to_contain_text("Loading")
    _dismiss(page, dialog)

    _trigger(page, second, "quickViewModal").click()
    expect(second_name).to_be_visible()
    pending[0].continue_()
    page.wait_for_function("(path) => window.completedGiftLoads.includes(path)", arg=path)
    expect(first_name).to_have_count(0)
    expect(second_name).to_be_visible()


@pytest.mark.parametrize("failure", ["http", "connection"])
def test_failed_split_load_has_no_actions_and_can_reopen(page, live_server, gifts_page, failure):
    first, second = gifts_page
    dialog = page.get_by_role("dialog", name="Split gift")
    first_name = dialog.get_by_role("heading", name="First fixture gift")
    second_name = dialog.get_by_role("heading", name="Second fixture gift")
    _trigger(page, first).click()
    expect(first_name).to_be_visible()
    _dismiss(page, dialog)

    def fail(route):
        if failure == "http":
            route.fulfill(status=503, content_type="text/plain", body="Service unavailable")
        else:
            route.abort("failed")

    url = f"{live_server}/items/{second}/split-modal"
    page.route(url, fail)
    _trigger(page, second).click()
    expect(dialog.get_by_role("alert")).to_contain_text("Couldn’t load this gift")
    expect(dialog.locator("form")).to_have_count(0)
    expect(first_name).to_have_count(0)
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_have_count(0)

    page.unroute(url)
    _trigger(page, second).click()
    expect(second_name).to_be_visible()
    expect(dialog.get_by_role("alert")).to_have_count(0)
    expect(dialog.get_by_role("button", name="Start Split")).to_be_enabled()
