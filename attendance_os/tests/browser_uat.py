"""Real Chromium operator smoke test. All files and policy are synthetic."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from app import create_app
from services.parser import SEMESTER
from tests.policy_fixtures import install_policy_fixtures
from tests.test_daily_operator import master, reader
from tests.test_transfers import two_sections, card


def main():
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch("app.ROOT", root))
        install_policy_fixtures(root, stack.callback)
        server = make_server("127.0.0.1", 0, create_app(root), threaded=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        stack.callback(server.server_close)
        stack.callback(worker.join, 5)
        stack.callback(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(origin)
            expect(page.locator("#setupNotice")).to_be_visible()
            page.get_by_role("link", name="Add a Course Master").click()
            master_file = root / "ISOM5510.xlsx"
            master_file.write_bytes(master("ISOM5510"))
            page.locator("#masterFile").set_input_files(master_file)
            expect(page.locator("#semesterForm")).to_be_visible()
            # A historical semester may no longer be in the rolling dropdown.
            page.locator("#masterSemester").select_option("other")
            page.locator("#masterOtherSemester").fill(SEMESTER)
            page.get_by_role("button", name="Add Course", exact=True).click()
            expect(page.locator("#masterStatus")).to_contain_text("Added ISOM5510")
            expect(page.locator("#records")).to_contain_text("ISOM5510")
            page.get_by_role("link", name="Work Queue", exact=True).click()
            files = []
            for session in range(1, 5):
                path = root / f"session-{session}.xlsx"
                path.write_bytes(reader("ISOM5510", session))
                files.append(path)
            page.locator("#file").set_input_files(files)
            expect(page.locator("#processing")).to_contain_text("Batch complete", timeout=30000)
            expect(page.locator("#result")).to_contain_text("4 successful")
            expect(page.locator("#readyCount")).to_have_text("3")
            expect(page.locator("#reviewCount")).to_have_text("1")
            page.get_by_role("link", name="Attendance Records", exact=True).click()
            expect(page.locator("#records")).to_contain_text("ISOM5510")
            page.get_by_role("link", name="Work Queue", exact=True).click()
            expect(page.locator("#result")).to_contain_text("Last Batch Upload Results")
            page.reload()
            expect(page.locator("#readyCount")).to_have_text("3")
            expect(page.locator("#result")).to_contain_text("4 successful")
            page.locator("#file").set_input_files(files[0])
            expect(page.locator("#result")).to_contain_text("Already Processed")
            expect(page.locator("#readyCount")).to_have_text("3")
            page.locator("#ready").get_by_role("button", name="View Email").first.click()
            expect(page.locator("#preview")).to_be_visible()
            expect(page.locator("#dialogBody")).to_contain_text("alex@example.test")
            page.locator("#preview").get_by_role("button", name="Close", exact=True).click()
            page.locator("#reviewList").get_by_role("button", name="Review Case").click()
            page.locator("[data-review-form] select[name=outcome]").select_option("handled_externally")
            page.locator("[data-review-form] textarea[name=note]").fill("Synthetic case handled.")
            page.get_by_role("button", name="Resolve Case", exact=True).click()
            expect(page.locator("#reviewCount")).to_have_text("0")
            page.reload()
            expect(page.locator("#reviewHistory")).to_be_visible()
            expect(page.locator("#reviewCount")).to_have_text("0")
            page.locator("#reviewHistoryLabel").click()
            page.locator("#reviewHistoryList details summary").click()
            expect(page.locator("#reviewHistoryList")).to_contain_text("Synthetic case handled.")
            page.get_by_role("button", name="View / Reopen Case").click()
            page.locator("[data-review-form] textarea[name=note]").fill("Synthetic follow-up.")
            page.get_by_role("button", name="Reopen Case", exact=True).click()
            expect(page.locator("#reviewCount")).to_have_text("1")
            # Register another course with two sections, approve two sessions
            # in the browser, and import the visitor in the target section.
            page.get_by_role("link", name="Attendance Records", exact=True).click()
            transfer_master = root / "ISOM5460.xlsx"
            transfer_master.write_bytes(two_sections("ISOM5460"))
            page.locator("#masterFile").set_input_files(transfer_master)
            expect(page.locator("#semesterForm")).to_be_visible()
            page.locator("#masterSemester").select_option("other")
            page.locator("#masterOtherSemester").fill(SEMESTER)
            page.get_by_role("button", name="Add Course", exact=True).click()
            expect(page.locator("#masterStatus")).to_contain_text("Added ISOM5460")
            page.locator("#records > details > summary").click()
            page.locator("#records summary").filter(has_text="ISOM5460").click()
            panel=page.locator("[data-transfer-panel]").filter(has=page.locator("[data-transfer-form]"))
            expect(panel).to_have_count(1)
            panel.locator("summary").first.click()
            form=panel.locator("[data-transfer-form]")
            form.locator("select[name=student_id]").select_option("100")
            form.locator("select[name=target]").select_option("L2")
            form.locator("input[name=sessions][value='1']").check()
            form.locator("input[name=sessions][value='2']").check()
            form.locator("textarea[name=note]").fill("Synthetic approved email.")
            form.get_by_role("button",name="Save Transfer").click()
            expect(page.locator("[data-transfer-status]")).to_have_text("Transfer saved.")
            expect(page.locator("[data-transfer-panel]").filter(has_text="Waiting for Target Export")).to_be_visible()
            page.get_by_role("link",name="Work Queue",exact=True).click()
            home_transfer=root/"transfer-home.xlsx"
            home_transfer.write_bytes(card("L1",1,[("100",False)],course="ISOM5460"))
            page.locator("#file").set_input_files(home_transfer)
            expect(page.locator("#dataWorkList")).to_contain_text("Waiting for Target Export",timeout=30000)
            page.locator("#dataWorkList").get_by_role("link",name="Open Student Case").click()
            expect(page.locator("#studentProfile")).to_contain_text("Alex Mock")
            expect(page.locator("#studentProfile")).to_contain_text("Waiting for Target Export")
            page.get_by_role("button",name="Open Conversation (0)").click()
            expect(page.locator("#dialogTitle")).to_contain_text("Student Conversation")
            expect(page.locator("[data-thread-reply] textarea")).to_be_visible()
            page.locator("[data-thread-reply] textarea").fill("May I transfer to the other section?")
            page.locator("[data-thread-reply]").get_by_role("button",name="Generate Reply").click()
            expect(page.locator("[data-reply-body]")).to_be_visible(timeout=30000)
            page.get_by_role("button",name="Save Edited Reply").click()
            expect(page.locator("[data-thread-status]")).to_contain_text("Edited reply saved")
            page.locator("#preview").get_by_role("button",name="Close",exact=True).click()
            page.get_by_role("link",name="Work Queue",exact=True).click()
            target_file=root/"transfer-target.xlsx"
            target_file.write_bytes(card("L2",1,[("100",True),("200",True)],course="ISOM5460"))
            page.locator("#file").set_input_files(target_file)
            expect(page.locator("#result")).to_contain_text("1 successful",timeout=30000)
            page.get_by_role("link",name="Attendance Records",exact=True).click()
            expect(page.locator("#records")).to_contain_text("Attended via Transfer")
            page.get_by_role("link",name="Student Cases",exact=True).click()
            page.locator("#studentSearch").fill("alex@example.test")
            page.get_by_role("button",name="Search",exact=True).click()
            expect(page.locator("#studentSearchResults").get_by_role("button",name="Open Student Case")).to_have_count(2)
            page.locator("#studentSearchResults article").filter(has_text="ISOM5460").get_by_role("button",name="Open Student Case").click()
            expect(page.locator("#studentProfile")).to_contain_text("Attended via Transfer")
            expect(page.locator("#studentEnrollment option")).to_have_count(2)
            profile_form=page.locator("#profileTransferForm")
            profile_form.locator("select[name=target]").select_option("L2")
            profile_form.locator("input[name=sessions][value='3']").check()
            profile_form.locator("textarea[name=note]").fill("Synthetic later approval from student profile.")
            profile_form.get_by_role("button",name="Save Transfer").click()
            expect(page.locator("#profileTransferStatus")).to_have_text("Transfer saved.")
            page.locator("#studentEnrollment").select_option(label=f"{SEMESTER} · ISOM5510 · L2")
            expect(page.locator("#studentProfile")).to_contain_text("ISOM5510")
            page.locator("#studentProfile").get_by_role("button",name="Review Case",exact=True).click()
            page.locator("[data-review-form] select[name=outcome]").select_option("handled_externally")
            page.locator("[data-review-form] textarea[name=note]").fill("Synthetic profile-based resolution.")
            page.get_by_role("button",name="Resolve Case",exact=True).click()
            expect(page.locator("#studentProfile")).to_contain_text("Resolved")
            assert not errors, errors
            browser.close()
        print("Chromium operator UAT passed: first setup, uploads, navigation, duplicate, draft, resolve/reopen.")


if __name__ == "__main__":
    main()
