"""Mobile first-gift feedback provides a path around preserved filters."""
import re

from playwright.sync_api import expect


# @spec VW-UI-012
def test_saved_gift_can_be_found_through_requests_when_a_search_hides_it(
    browser, live_server, browser_app
):
    from models import User, db

    with browser_app.app_context():
        db.session.add(User(name="Filtered gift tester", email="filtered-gift@example.invalid"))
        db.session.commit()

    context = browser.new_context(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, service_workers="block"
    )
    try:
        # The route and alert do not depend on third-party styles or fonts.
        context.route("https://**/*", lambda route: route.abort())
        page = context.new_page()
        page.goto(f"{live_server}/login")
        page.get_by_label("Your name").fill("Filtered gift tester")
        page.get_by_role("button", name="Log in").tap()
        expect(page.get_by_role("heading", name="Recently Added Wishes")).to_be_visible()

        page.goto(f"{live_server}/items?q=not-matching")
        page.get_by_role("link", name=re.compile(r"\bAdd new item\b", re.I)).first.tap()
        expect(page.get_by_role("heading", name="Add a new wishlist item")).to_be_visible()
        page.get_by_label("Description").fill("A gift that is saved")
        page.get_by_role("button", name="Save item").tap()

        expect(page).to_have_url(re.compile(r"/items\?.*q=not-matching"))
        alert = page.get_by_role("alert").filter(has_text="Item added to your wishlist!")
        expect(alert).to_contain_text("Filters may hide it here.")
        expect(page.get_by_text("A gift that is saved", exact=True)).to_have_count(0)
        alert.get_by_role("link", name="Find it in My Requests").tap()
        expect(page).to_have_url(re.compile(r"/my-requests$"))
        expect(page.get_by_text("A gift that is saved", exact=True)).to_be_visible()
    finally:
        context.close()
