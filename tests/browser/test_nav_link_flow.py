"""The current link is visible and announced on desktop and mobile."""

import re

import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize(
    ("width", "label", "path"),
    [
        (1280, "All Gifts", "/items"),
        (1280, "My Claims", "/my-claims"),
        (375, "Gifts", "/items"),
        (375, "Claims", "/my-claims"),
    ],
)
def test_visible_navigation_exposes_the_current_page(
    page, live_server, browser_app, width, label, path
):
    from models import User, db

    with browser_app.app_context():
        db.session.add(User(name="Navigation fixture viewer", email="nav@example.invalid"))
        db.session.commit()

    page.set_viewport_size({"width": width, "height": 850})
    page.goto(f"{live_server}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Navigation fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(live_server + path)

    nav = page.get_by_role("navigation", name="Main", exact=True)
    current = nav.locator('a[aria-current="page"]')
    expect(current).to_have_count(1)
    expect(current).to_have_accessible_name(label)
    expect(current).to_have_class(re.compile(r"\bactive\b"))
    expect(current).to_have_attribute("href", path)
