"""Capture screenshots of every Sealit page (desktop + a couple mobile).

Requires the demo seed (_seed_demo.py with DATABASE_URL pointing at the
temp smoke DB) and a running server on http://127.0.0.1:8765.
Output: <project>/screenshots/*.png
"""
import json
import os

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "screenshots")
os.makedirs(OUT, exist_ok=True)

with open(os.path.join(HERE, "_demo_info.json"), encoding="utf-8") as fh:
    info = json.load(fh)


def shoot(page, name, url):
    page.goto(BASE + url, wait_until="networkidle")
    page.wait_for_timeout(400)
    path = os.path.join(OUT, name)
    page.screenshot(path=path, full_page=True)
    print("captured", name, "->", url)


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)

    # --- anonymous pages ---
    anon = browser.new_context(viewport={"width": 1440, "height": 900})
    page = anon.new_page()
    shoot(page, "01-login.png", "/accounts/login/")
    shoot(page, "02-register.png", "/accounts/register/")
    shoot(page, "03-password-reset.png", "/accounts/password-reset/")
    anon.close()

    # --- logged-in demo user ---
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.goto(BASE + "/accounts/login/", wait_until="networkidle")
    page.fill('input[name="username"]', "demo@sealit.local")
    page.fill('input[name="password"]', "DemoPass!123")
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)

    shoot(page, "04-dashboard.png", "/")
    shoot(page, "05-products-list.png", "/products/")
    shoot(page, "06-product-detail.png", f"/products/{info['camera_id']}/")
    shoot(page, "07-product-add.png", "/products/add/")
    shoot(page, "08-purchases-list.png", "/purchases/")
    shoot(page, "09-purchase-detail.png", f"/purchases/{info['purchase_id']}/")
    shoot(page, "10-purchase-add.png", "/purchases/add/")
    shoot(page, "11-evidence-inbox.png", "/evidence/")
    shoot(page, "12-evidence-needs-review.png", "/evidence/?status=NEEDS_REVIEW")
    shoot(page, "13-evidence-detail.png", f"/evidence/{info['evidence_detail_id']}/")
    shoot(page, "14-evidence-review.png", f"/evidence/{info['evidence_review_id']}/review/")
    shoot(page, "15-evidence-add.png", "/evidence/add/")
    shoot(page, "16-warranties.png", "/warranties/")
    shoot(page, "17-warranty-detail.png", f"/warranties/{info['warranty_id']}/")
    shoot(page, "18-service-history.png", "/service/")
    shoot(page, "19-ownership.png", "/ownership/")
    shoot(page, "20-passport.png", f"/passports/{info['camera_id']}/")
    shoot(page, "21-passport-pdf-options.png", f"/passports/{info['camera_id']}/pdf/")
    shoot(page, "22-sharing.png", "/sharing/")
    shoot(page, "23-gmail.png", "/integrations/gmail/")
    shoot(page, "24-notifications.png", "/notifications/")
    shoot(page, "25-settings.png", "/accounts/settings/")
    ctx.close()

    # --- public share link (logged out) ---
    pub = browser.new_context(viewport={"width": 1440, "height": 900})
    ppage = pub.new_page()
    shoot(ppage, "26-public-share.png", f"/sharing/link/{info['share_token']}/")
    shoot(ppage, "27-share-denied.png", "/sharing/link/not-a-real-token/")
    pub.close()

    # --- mobile ---
    mob = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    mpage = mob.new_page()
    mpage.goto(BASE + "/accounts/login/", wait_until="networkidle")
    mpage.fill('input[name="username"]', "demo@sealit.local")
    mpage.fill('input[name="password"]', "DemoPass!123")
    mpage.click('button[type="submit"]')
    mpage.wait_for_load_state("networkidle")
    mpage.wait_for_timeout(500)
    shoot(mpage, "28-mobile-dashboard.png", "/")
    shoot(mpage, "29-mobile-products.png", "/products/")
    shoot(mpage, "30-mobile-review.png", f"/evidence/{info['evidence_review_id']}/review/")
    mob.close()

    browser.close()
print("DONE ->", OUT)
