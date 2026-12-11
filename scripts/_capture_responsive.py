"""Capture responsive-layout verification shots at desktop-wide, tablet
and phone widths against the temp smoke DB."""
import json
import os

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "screenshots")
with open(os.path.join(HERE, "_demo_info.json"), encoding="utf-8") as fh:
    info = json.load(fh)


def login(page):
    page.goto(BASE + "/accounts/login/", wait_until="networkidle")
    page.fill('input[name="username"]', "demo@sealit.local")
    page.fill('input[name="password"]', "DemoPass!123")
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)


def shoot(page, name, url):
    page.goto(BASE + url, wait_until="networkidle")
    page.wait_for_timeout(350)
    page.screenshot(path=os.path.join(OUT, name), full_page=True)
    print("captured", name)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)

    wide = browser.new_context(viewport={"width": 1920, "height": 1080})
    page = wide.new_page()
    login(page)
    shoot(page, "r01-wide-dashboard.png", "/")
    shoot(page, "r02-wide-passport.png", f"/passports/{info['camera_id']}/")
    wide.close()

    tablet = browser.new_context(viewport={"width": 834, "height": 1112})
    page = tablet.new_page()
    login(page)
    shoot(page, "r03-tablet-dashboard.png", "/")
    shoot(page, "r04-tablet-evidence-add.png", "/evidence/add/")
    shoot(page, "r05-tablet-review.png", f"/evidence/{info['evidence_review_id']}/review/")
    shoot(page, "r06-tablet-product.png", f"/products/{info['camera_id']}/")
    tablet.close()

    mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page = mobile.new_page()
    login(page)
    shoot(page, "r07-mobile-evidence-add.png", "/evidence/add/")
    shoot(page, "r08-mobile-dashboard.png", "/")
    mobile.close()
    browser.close()
print("DONE")
