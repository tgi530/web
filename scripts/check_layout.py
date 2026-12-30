"""Responsive and keyboard smoke checks. Do not execute external scripts."""
from pathlib import Path
import re
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check(page, source, width):
    page.route(re.compile(r"^https?://"), lambda route: route.abort())
    page.goto(source.as_uri(), wait_until="load")
    assert page.locator("img").first.evaluate("(img) => img.naturalWidth > 0")
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.classList.contains('skip-link')")
    assert page.locator(".skip-link").evaluate("(el) => el.getBoundingClientRect().top >= 0")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Horizontal overflow at {width}px"
    for link in page.locator("nav a").all():
        target = link.get_attribute("href")
        link.click()
        if target == "#top":
            assert page.evaluate("window.scrollY") == 0
        else:
            assert page.locator(target).evaluate("(el) => el.getBoundingClientRect().bottom > 0")
            if source.name == "index.html":
                assert page.locator(target).evaluate("""el => {
                    const heading = el.querySelector("h2") || el;
                    return heading.getBoundingClientRect().top >=
                      document.querySelector("nav").getBoundingClientRect().bottom - 2;
                }"""), f"Sticky nav covers {target} at {width}px"
    assert page.locator("#resources .resource-card").count() == 5
    assert page.locator("#meetings .meeting-card").count() == 7
    assert page.locator(".quote-block").count() == 7


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (320, 375, 390, 600, 768, 1024, 1440):
            page = browser.new_page(viewport={"width": width, "height": 900},
                                    reduced_motion="reduce")
            check(page, ROOT / "index.html", width)
            print(f"Responsive and keyboard check passed at {width}px")
            page.close()
        browser.close()
