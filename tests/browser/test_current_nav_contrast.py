"""The current navigation item has a visible cue in either theme."""

import re

import pytest
from playwright.sync_api import expect

from models import User, db


def _relative_luminance(css_rgb):
    match = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", css_rgb)
    assert match, css_rgb
    channels = (int(value) / 255 for value in match.groups())
    linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
    return sum(channel * weight for channel, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def _contrast(first, second):
    dark, light = sorted((_relative_luminance(first), _relative_luminance(second)))
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("viewport", [1280, 320], ids=["desktop", "phone"])
def test_current_navigation_has_readable_label_and_non_color_cue(page, browser_name, live_server, browser_app, theme, viewport):
    with browser_app.app_context():
        db.session.add(User(name="Theme fixture viewer", email="theme-fixture@example.invalid"))
        db.session.commit()

    page.set_viewport_size({"width": viewport, "height": 850})
    page.add_init_script(f"localStorage.setItem('theme', {theme!r});")
    page.goto(f"{live_server}/login?next=/items")
    name = page.get_by_label("Your name")
    name.fill("Theme fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(f"{live_server}/items")
    expect(page.locator("html")).to_have_attribute("data-theme", theme)

    nav = page.get_by_role("navigation", name="Main", exact=True)
    current = nav.locator('a[aria-current="page"]')
    expect(current).to_have_count(1)
    expect(current).to_have_accessible_name("All Gifts" if viewport == 1280 else "Gifts")
    # The persisted theme can be applied after the first paint. Let
    # CSS transitions finish before measuring the actual palette.
    current.evaluate("""async link => {
        const nav = link.closest('nav');
        const styles = [link, nav].flatMap(node => {
            getComputedStyle(node).color;
            return node.getAnimations();
        });
        await Promise.allSettled(styles.map(animation => animation.finished));
    }""")
    if viewport == 1280:
        current.hover()
        expect(current.get_by_text("All Gifts")).to_have_css("opacity", "1")
        foreground, background, image, marker = current.evaluate("""link => {
            const style = getComputedStyle(link);
            return [style.color, style.backgroundColor, style.backgroundImage, style.boxShadow];
        }""")
        # Older versions used white text over a gradient. Check its endpoints to
        # explain a failing baseline as well as solid colors after the change.
        colors = re.findall(r"rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)", image)
        ratio = min(_contrast(foreground, color) for color in (colors or [background]))
        assert ratio >= 4.5, f"{theme} desktop active label contrast is {ratio:.2f}:1"
        assert "inset" in marker, "The current link needs a cue other than a color change"
    else:
        foreground, background = current.evaluate("""link => [
            getComputedStyle(link).color,
            getComputedStyle(link.closest('nav')).backgroundColor,
        ]""")
        assert _contrast(foreground, background) >= 4.5
        expect(current.get_by_text("Gifts", exact=True)).to_have_css("text-decoration-line", "underline")

    # Another link stays unmarked, and the keyboard focus indicator still works.
    home = nav.get_by_role("link", name="Home", exact=True)
    expect(home).not_to_have_attribute("aria-current", "page")
    # WebKit's Tab traversal depends on the host's keyboard access setting.
    # Both engines must keep the link focusable; Chromium also checks the ring.
    page.keyboard.press("Tab")
    home.focus()
    expect(home).to_be_focused()
    if browser_name == "chromium":
        expect(home).to_have_css("outline-style", "solid")


def test_desktop_current_link_keeps_a_marker_in_forced_colors(page, browser_name, live_server, browser_app):
    if browser_name != "chromium":
        pytest.skip("The test emulates Chromium's forced-colors mode")
    with browser_app.app_context():
        db.session.add(User(name="Forced color fixture viewer", email="forced-fixture@example.invalid"))
        db.session.commit()
    page.set_viewport_size({"width": 1280, "height": 850})
    page.emulate_media(forced_colors="active")
    page.goto(f"{live_server}/login?next=/items")
    name = page.get_by_label("Your name")
    name.fill("Forced color fixture viewer")
    name.press("Enter")
    expect(page).to_have_url(f"{live_server}/items")
    current = page.get_by_role("navigation", name="Main", exact=True).locator('a[aria-current="page"]')
    expect(current).to_have_css("border-inline-start-width", "3px")
    expect(current).to_have_css("border-inline-start-style", "solid")
