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


@pytest.mark.parametrize(
    ("path", "wide_label", "narrow_label"),
    [("/items", "All Gifts", "Gifts"), ("/my-claims", "My Claims", "Claims")],
)
def test_current_link_moves_between_navigation_layouts(
    page, live_server, browser_app, path, wide_label, narrow_label
):
    from models import User, db

    with browser_app.app_context():
        db.session.add(User(name="Resize fixture viewer", email="resize@example.invalid"))
        db.session.commit()

    page.goto(f"{live_server}/login?next={path}")
    name = page.get_by_label("Your name")
    name.fill("Resize fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(live_server + path)

    for width in (1024, 769, 768, 320, 1024):
        page.set_viewport_size({"width": width, "height": 850})
        page.wait_for_function("width => window.innerWidth === width", arg=width)
        # WebKit can reserve space for the scrollbar before matching the
        # media query. Assert the actual breakpoint, not the outer width.
        mobile, desktop = page.evaluate("""() => [
            matchMedia('(max-width: 768px)').matches,
            matchMedia('(min-width: 769px)').matches,
        ]""")
        assert mobile != desktop
        if width <= 768:
            assert mobile
        if width == 1024:
            assert desktop
        nav = page.get_by_role("navigation", name="Main", exact=True)
        expect(nav).to_have_count(1)
        current = nav.locator('a[aria-current="page"]')
        expect(current).to_have_count(1)
        expect(current).to_have_accessible_name(narrow_label if mobile else wide_label)
        expect(current).to_have_class(re.compile(r"\bactive\b"))
        expect(current).to_have_attribute("href", path)
        expect(page).to_have_url(live_server + path)
