"""Take the README screenshots of a running platform with Playwright.

Usage (with the stack running and `manage.py seed_demo` loaded):

    uv run --with playwright playwright install chromium   # once
    uv run --with playwright python scripts/take_screenshots.py \
        --base-url http://localhost:8000 --username demo --password iot-demo-2026

Writes PNG files to docs/screenshots/. Playwright is only needed for this
script, so it is not a project dependency (uv fetches it on demand). The
script registers a temporary "Weather station" device to capture the API key
page and the empty device page, then deletes it again. It exits with status 1
if a page logs a JavaScript error.
"""

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--username", default="demo")
    parser.add_argument("--password", default="iot-demo-2026")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 860})
        page.on("pageerror", lambda error: errors.append(f"{page.url}: {error}"))
        page.on(
            "console",
            lambda msg: errors.append(f"{page.url}: {msg.text}") if msg.type == "error" else None,
        )

        def check_width(target):
            # The layout must never scroll sideways (down to phone width).
            overflow = target.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            if overflow > 0:
                errors.append(f"{target.url}: page is {overflow}px wider than the window")

        def shot(name, full_page=True):
            check_width(page)
            page.screenshot(path=OUT / f"{name}.png", full_page=full_page)
            print(f"saved docs/screenshots/{name}.png")

        # Log in.
        page.goto(f"{args.base_url}/accounts/login/")
        shot("login", full_page=False)
        page.fill("#id_username", args.username)
        page.fill("#id_password", args.password)
        page.click("main button[type=submit]")
        page.wait_for_url(f"{args.base_url}/")

        # Dashboard.
        shot("dashboard")

        # Device page of the greenhouse sensor (seed_demo), after the chart has drawn.
        page.click(".tag__name a:text('Greenhouse sensor')")
        page.wait_for_selector("[data-chart-canvas]")
        page.wait_for_timeout(1500)
        shot("device")

        # The 24 h range of the same chart, cropped to the recorder.
        page.click("[data-chart-range='24h']")
        page.wait_for_timeout(1200)
        page.locator(".recorder").screenshot(path=OUT / "chart-24h.png")
        print("saved docs/screenshots/chart-24h.png")

        # Register a temporary device: the one-time key page with examples.
        page.goto(f"{args.base_url}/devices/new/")
        page.fill("#id_name", "Weather station")
        page.fill("#id_location", "Roof")
        page.click("main button[type=submit]")
        page.wait_for_selector("#api-key")
        shot("api-key")

        # Its device page before any data: the empty state is instructions.
        page.click(".back-link")
        page.wait_for_selector("[data-first-reading]")
        shot("device-empty")

        # Phone width: the dashboard, plus a width check of every other page.
        phone = browser.new_page(viewport={"width": 360, "height": 800}, device_scale_factor=2)
        phone.context.add_cookies(page.context.cookies())
        phone.goto(f"{args.base_url}/")
        check_width(phone)
        phone.screenshot(path=OUT / "dashboard-mobile.png", full_page=True)
        print("saved docs/screenshots/dashboard-mobile.png")
        for path in (page.url, page.url + "key/", page.url + "edit/", "/devices/new/"):
            phone.goto(path if path.startswith("http") else args.base_url + path)
            check_width(phone)
        phone.goto(f"{args.base_url}/")
        phone.click(".tag__name a:text('Greenhouse sensor')")
        phone.wait_for_timeout(1000)
        check_width(phone)

        # Delete the temporary device again (through the confirmation page).
        page.click("a.button--danger")
        page.click("button.button--danger")
        page.wait_for_url(f"{args.base_url}/")

        browser.close()

    if errors:
        print("JavaScript errors:", *errors, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
