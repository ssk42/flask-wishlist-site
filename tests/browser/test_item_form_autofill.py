"""Autofill may finish after the user has changed the draft or product link."""
import pytest
from playwright.sync_api import expect


INITIAL_URL = "https://example.invalid/gift-that-was-requested"
OTHER_URL = "https://example.invalid/another-gift"
METADATA = {
    "title": "Fetched description",
    "price": 45.50,
    "image_url": "https://example.invalid/fetched.png",
    "category": "Fetched category",
}


@pytest.fixture(params=["add", "edit"])
def gift_form(request, browser, browser_app, live_server):
    from models import Item, User, db

    with browser_app.app_context():
        user = User(name="Fixture gift editor", email="editor@example.invalid")
        db.session.add(user)
        db.session.flush()
        gift = Item(description="Old description", user_id=user.id)
        db.session.add(gift)
        db.session.commit()
        user_id, gift_id = user.id, gift.id

    client = browser_app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(user_id)
        session["_fresh"] = True

    context = browser.new_context(service_workers="block")
    context.add_cookies([{"name": "session", "value": client.get_cookie("session").value, "url": live_server}])
    context.route("https://**/*", lambda route: route.abort())
    try:
        page = context.new_page()
        path = "/submit_item" if request.param == "add" else f"/edit_item/{gift_id}"
        page.goto(live_server + path)
        yield page
    finally:
        context.close()


def _start_autofill(page, url=INITIAL_URL):
    pending = []
    page.route("**/api/fetch-metadata", lambda route: pending.append(route), times=1)
    page.locator("#link").fill(url)
    button = page.locator("#autofill-btn")
    with page.expect_request("**/api/fetch-metadata") as seen:
        button.click()
    assert seen.value.post_data_json == {"url": url}
    expect(button).to_be_disabled()
    assert len(pending) == 1
    return pending[0], button


# @spec OWN-ITEM-023
def test_late_autofill_does_not_overwrite_manual_changes(gift_form):
    page = gift_form
    page.locator("#category").fill("My chosen category")
    route, button = _start_autofill(page)
    page.locator("#description").fill("My description typed while waiting")
    page.locator("#price").fill("9.75")
    route.fulfill(json=METADATA)
    expect(button).to_be_enabled()
    expect(page.locator("#description")).to_have_value("My description typed while waiting")
    expect(page.locator("#price")).to_have_value("9.75")
    expect(page.locator("#image_url")).to_have_value(METADATA["image_url"])
    expect(page.locator("#category")).to_have_value("My chosen category")


# @spec OWN-ITEM-023
def test_late_autofill_from_different_link_does_not_apply(gift_form):
    page = gift_form
    page.locator("#description").fill("Description for the replacement link")
    route, button = _start_autofill(page)
    page.locator("#link").fill(OTHER_URL)
    route.fulfill(json=METADATA)
    expect(button).to_be_enabled()
    expect(page.locator("#link")).to_have_value(OTHER_URL)
    expect(page.locator("#description")).to_have_value("Description for the replacement link")
    expect(page.locator("#price")).to_have_value("")
    expect(page.locator("#image_url")).to_have_value("")
    expect(page.locator("#category")).to_have_value("")
    assert not page.locator("#link").evaluate("el => el.classList.contains('is-valid')")


def test_current_autofill_still_populates_unedited_fields(gift_form):
    page = gift_form
    route, button = _start_autofill(page)
    route.fulfill(json=METADATA)
    expect(button).to_be_enabled()
    expect(page.locator("#description")).to_have_value(METADATA["title"])
    expect(page.locator("#price")).to_have_value("45.5")
    expect(page.locator("#image_url")).to_have_value(METADATA["image_url"])
    expect(page.locator("#category")).to_have_value(METADATA["category"])


# @spec OWN-ITEM-023
def test_late_autofill_does_not_refill_a_field_the_user_cleared(gift_form):
    page = gift_form
    route, button = _start_autofill(page)
    price = page.locator("#price")
    image = page.locator("#image_url")
    price.fill("9.75")
    price.fill("")
    image.fill("https://example.invalid/my-image.png")
    image.fill("")
    route.fulfill(json=METADATA)
    expect(button).to_be_enabled()
    expect(price).to_have_value("")
    expect(image).to_have_value("")
    expect(page.locator("#description")).to_have_value(METADATA["title"])


# @spec OWN-ITEM-023
@pytest.mark.parametrize("failure", ["metadata", "network"])
def test_stale_autofill_failure_does_not_interrupt_a_new_link(gift_form, failure):
    page = gift_form
    dialogs = []

    def dismissed(dialog):
        dialogs.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", dismissed)
    route, button = _start_autofill(page)
    page.locator("#link").fill(OTHER_URL)
    if failure == "metadata":
        route.fulfill(status=400, json={"error": "fixture failure"})
    else:
        route.abort()
    expect(button).to_be_enabled()
    assert not dialogs

    retry, button = _start_autofill(page, OTHER_URL)
    retry.fulfill(json=METADATA)
    expect(button).to_be_enabled()
    expect(page.locator("#description")).to_have_value(METADATA["title"])
    assert not dialogs


# @spec OWN-ITEM-023
@pytest.mark.parametrize("response_first", [False, True], ids=["save-while-pending", "save-after-metadata"])
def test_narrow_form_saves_manual_draft_while_metadata_is_in_flight(gift_form, browser_app, response_first):
    from models import Item, db

    page = gift_form
    page.set_viewport_size({"width": 390, "height": 844})
    route, autofill = _start_autofill(page)
    description = "My saved draft on a narrow screen"
    page.locator("#description").fill(description)
    page.locator("#price").fill("19.75")
    page.locator("#category").fill("My category")
    save = page.locator("form[data-item-form] button[type=submit]")
    expect(save).to_be_enabled()
    if response_first:
        route.fulfill(json=METADATA)
        expect(autofill).to_be_enabled()
    else:
        expect(autofill).to_be_disabled()

    notice = "Item updated successfully" if "/edit_item/" in page.url else "Item added to your wishlist"
    save.click()
    expect(page.get_by_role("alert").filter(has_text=notice)).to_be_visible()
    if not response_first:
        route.abort()  # Release the intercepted request even though the old form is gone.
    with browser_app.app_context():
        gift = Item.query.filter_by(description=description).one()
        assert gift.price == 19.75
        assert gift.category == "My category"
        assert gift.link == INITIAL_URL
        assert (gift.image_url or "") == (METADATA["image_url"] if response_first else "")
