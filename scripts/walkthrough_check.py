"""Sequential module-by-module walkthrough against a RUNNING Sealit server
(demo account). Exercises the main page/action of every module in order and
captures screenshots into screenshots/walkthrough/. Prints PASS/FAIL per step.

Usage: python scripts/walkthrough_check.py [--base http://127.0.0.1:8000]
"""
import io
import json
import os
import re
import zipfile

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "screenshots", "walkthrough")
os.makedirs(OUT, exist_ok=True)
RESULTS = []


def step(module, name, fn):
    try:
        fn()
        RESULTS.append({"module": module, "step": name, "status": "PASS"})
        print(f"PASS  [{module}] {name}", flush=True)
    except Exception as exc:
        RESULTS.append({"module": module, "step": name, "status": "FAIL", "detail": f"{type(exc).__name__}: {exc}"[:300]})
        print(f"FAIL  [{module}] {name}: {type(exc).__name__}: {exc}", flush=True)


def shot(page, name):
    page.screenshot(path=os.path.join(OUT, name), full_page=True)


def assert_text(page, text):
    content = page.content()
    assert text in content, f"missing text: {text!r}"


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
    page = ctx.new_page()
    page.on("dialog", lambda d: d.accept())

    # 1 AUTH
    def auth_login_page():
        page.goto(BASE + "/accounts/login/", wait_until="networkidle")
        assert_text(page, "Sign in with Google")
        shot(page, "01-auth-login.png")

    def auth_login():
        page.fill('input[name="username"]', "demo@sealit.local")
        page.fill('input[name="password"]', "DemoPass!123")
        page.click('button[type="submit"]')
        page.wait_for_load_state("networkidle")
        assert_text(page, "Dashboard")

    def auth_google_unconfigured():
        # Fresh logged-out context: tapping the button (no app creds saved
        # yet) must fall back gracefully to the login page with a message.
        anon = browser.new_context()
        apage = anon.new_page()
        apage.goto(BASE + "/accounts/login/", wait_until="networkidle")
        apage.click("text=Sign in with Google")
        apage.wait_for_load_state("networkidle")
        assert "Welcome back" in apage.content()
        anon.close()

    # 2 DASHBOARD
    def dashboard():
        page.goto(BASE + "/", wait_until="networkidle")
        for text in ["Registered products", "Active warranties", "Expiring soon", "Evidence awaiting review"]:
            assert_text(page, text)
        shot(page, "02-dashboard.png")

    # 3 PRODUCTS
    def products_list_search():
        page.goto(BASE + "/products/", wait_until="networkidle")
        page.fill('input[name="q"]', "CANNONR50-2026-0042")
        page.click("button:has-text('Search')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "EOS R50 Camera")
        shot(page, "03-products-list.png")

    def products_detail():
        page.goto(BASE + "/products/1/", wait_until="networkidle")
        # (& renders as &amp; in serialized HTML — assert on body copy instead)
        for text in ["Canon", "Identifiers", "TechWorld Care", "Service history"]:
            assert_text(page, text)
        shot(page, "04-product-detail.png")

    def products_create():
        page.goto(BASE + "/products/add/", wait_until="networkidle")
        page.fill('input[name="name"]', "Walkthrough Widget")
        page.select_option('select[name="acquisition_type"]', "OTHER")
        page.click("button:has-text('Save product')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Walkthrough Widget")

    # 4 PURCHASES
    def purchases():
        page.goto(BASE + "/purchases/?q=INV-1001", wait_until="networkidle")
        assert_text(page, "INV-1001")
        page.goto(BASE + "/purchases/1/", wait_until="networkidle")
        assert_text(page, "TechWorld")
        shot(page, "05-purchase-detail.png")

    # 5 EVIDENCE + OCR + REVIEW + CAMERA PAGE
    created = {}

    def evidence_create_and_review():
        import uuid

        suffix = uuid.uuid4().hex[:6].upper()
        invoice_no = f"INV-WALK-{suffix}"  # unique per run (duplicate detection is per-user)
        page.goto(BASE + "/evidence/add/", wait_until="networkidle")
        page.fill('input[name="title"]', "Walkthrough receipt")
        page.select_option('select[name="evidence_type"]', "PURCHASE_INVOICE")
        page.select_option('select[name="source_type"]', "SMS_PASTE")
        page.fill('textarea[name="raw_text"]',
                  f"Walkthrough Store\nInvoice No: {invoice_no}\nDate: 2026-12-11\nWidget x1  42.00\nGrand Total: 42.00 USD\n")
        page.click("button:has-text('Add to inbox')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Needs review")
        match = re.search(r"/evidence/(\d+)/", page.url)
        created["evidence_id"] = match.group(1)
        # review + accept
        page.goto(BASE + f"/evidence/{created['evidence_id']}/review/", wait_until="networkidle")
        assert_text(page, invoice_no)
        page.click("button:has-text('Accept & save')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Accepted")
        shot(page, "06-evidence-review-accepted.png")

    def evidence_inbox_and_camera():
        page.goto(BASE + "/evidence/?status=ACCEPTED", wait_until="networkidle")
        assert_text(page, "Walkthrough receipt")
        page.goto(BASE + "/evidence/camera/", wait_until="networkidle")
        assert "getUserMedia" in page.content()
        shot(page, "07-evidence-camera.png")

    # 6 WARRANTIES
    def warranties():
        page.goto(BASE + "/warranties/add/", wait_until="networkidle")
        page.select_option('select[name="product"]', "1")
        page.fill('input[name="provider"]', "Walkthrough Cover")
        page.select_option('select[name="coverage_type"]', "EXTENDED")
        page.fill('input[name="start_date"]', "2026-12-01")
        page.fill('input[name="end_date"]', "2027-12-01")
        page.click("button:has-text('Save warranty')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Walkthrough Cover")
        shot(page, "08-warranty-detail.png")

    # 7 SERVICE
    def service():
        page.goto(BASE + "/service/add/", wait_until="networkidle")
        page.select_option('select[name="product"]', "1")
        page.select_option('select[name="service_type"]', "INSPECTION")
        page.fill('input[name="service_date"]', "2026-12-11")
        page.fill('input[name="provider"]', "Walkthrough Fix")
        page.fill('textarea[name="work_performed"]', "Inspected; all good.")
        page.fill('input[name="currency"]', "USD")
        page.click("button:has-text('Save service record')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Walkthrough Fix")

    # 8 OWNERSHIP
    def ownership():
        page.goto(BASE + "/ownership/add/", wait_until="networkidle")
        page.select_option('select[name="product"]', "3")  # Heritage Watch in demo seed
        page.select_option('select[name="event_type"]', "GIFT")
        page.fill('input[name="event_date"]', "2026-12-11")
        page.fill('input[name="previous_owner_description"]', "Walkthrough Giver")
        page.fill('input[name="new_owner_description"]', "Demo User")
        page.click("button:has-text('Record event')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Walkthrough Giver")
        shot(page, "09-ownership.png")

    # 9 PASSPORT + PDF
    def passport_pdf():
        page.goto(BASE + "/passports/1/", wait_until="networkidle")
        assert_text(page, "Product passport")
        page.goto(BASE + "/passports/1/pdf/", wait_until="networkidle")
        with page.expect_download() as dl:
            page.click("button:has-text('Generate PDF')")
        download = dl.value
        path = os.path.join(OUT, "passport.pdf")
        download.save_as(path)
        with open(path, "rb") as fh:
            assert fh.read(4) == b"%PDF"
        shot(page, "10-passport-pdf-options.png")

    # 10 SHARING
    share_state = {}

    def sharing_create_and_open():
        page.goto(BASE + "/sharing/", wait_until="networkidle")
        # The link form is the one containing the optional link-password field.
        form = page.locator("form").filter(has=page.locator('input[name="password"]')).first
        form.locator('select[name="product"]').select_option("1")
        form.locator('input[name="sections"]').first.check()
        form.locator("button:has-text('Create link')").click()
        page.wait_for_load_state("networkidle")
        url = page.locator("input[readonly]").first.input_value()
        assert "/sharing/link/" in url, url
        share_state["url"] = url
        shot(page, "11-sharing-manage.png")
        pub = browser.new_context()
        ppage = pub.new_page()
        ppage.goto(url, wait_until="networkidle")
        assert_text(ppage, "EOS R50 Camera")
        assert_text(ppage, "Product identity")
        pub.close()

    def sharing_revoke():
        page.goto(BASE + "/sharing/", wait_until="networkidle")
        page.get_by_role("button", name="Revoke").first.click()
        page.wait_for_load_state("networkidle")
        pub = browser.new_context()
        ppage = pub.new_page()
        response = ppage.goto(share_state["url"], wait_until="networkidle")
        assert response is not None and response.status == 404, f"expected 404 after revoke, got {response.status if response else None}"
        pub.close()

    # 11 GMAIL / GOOGLE APP CONFIG
    def gmail_page():
        page.goto(BASE + "/integrations/gmail/", wait_until="networkidle")
        assert_text(page, "App OAuth credentials (staff only)")
        assert_text(page, "/integrations/gmail/callback/")
        shot(page, "12-gmail.png")

    # 12 NOTIFICATIONS
    def notifications():
        page.goto(BASE + "/notifications/reminders/add/", wait_until="networkidle")
        page.fill('input[name="title"]', "Walkthrough reminder")
        page.fill('input[name="due_date"]', "2026-12-20")
        page.click("button:has-text('Save reminder')")
        page.wait_for_load_state("networkidle")
        assert_text(page, "Walkthrough reminder")

    # 13 SETTINGS + EXPORT
    def settings_export():
        page.goto(BASE + "/accounts/settings/", wait_until="networkidle")
        assert_text(page, "demo@sealit.local")
        with page.expect_download() as dl:
            page.click("text=Export my records (ZIP)")
        download = dl.value
        path = os.path.join(OUT, "export.zip")
        download.save_as(path)
        with zipfile.ZipFile(path) as archive:
            assert "data.json" in archive.namelist()
            assert "manifest.json" in archive.namelist()
        shot(page, "13-settings.png")

    sequence = [
        ("1 Auth", "login page + Google button renders", auth_login_page),
        ("1 Auth", "email/password login", auth_login),
        ("1 Auth", "Google sign-in (unconfigured fallback)", auth_google_unconfigured),
        ("2 Dashboard", "widgets render from records", dashboard),
        ("3 Products", "search by serial number", products_list_search),
        ("3 Products", "product detail sections", products_detail),
        ("3 Products", "create product", products_create),
        ("4 Purchases", "search + detail", purchases),
        ("5 Evidence/OCR", "paste receipt -> extract -> review -> accept", evidence_create_and_review),
        ("5 Evidence", "inbox filter + camera page", evidence_inbox_and_camera),
        ("6 Warranties", "create coverage", warranties),
        ("7 Service", "add service record", service),
        ("8 Ownership", "record ownership event", ownership),
        ("9 Passport", "passport page + PDF download", passport_pdf),
        ("10 Sharing", "create link + open publicly", sharing_create_and_open),
        ("10 Sharing", "revoke link -> access denied", sharing_revoke),
        ("11 Gmail/Google", "staff app-config + redirect URIs", gmail_page),
        ("12 Notifications", "create reminder", notifications),
        ("13 Settings", "profile + ZIP export download", settings_export),
    ]
    for module, name, fn in sequence:
        step(module, name, fn)

    ctx.close()
    browser.close()

summary = {"passed": sum(1 for r in RESULTS if r["status"] == "PASS"), "failed": sum(1 for r in RESULTS if r["status"] == "FAIL"), "results": RESULTS}
with open(os.path.join(OUT, "results.json"), "w", encoding="utf-8") as fh:
    json.dump(summary, fh, indent=2)
print(f"\nSUMMARY passed={summary['passed']} failed={summary['failed']}")
