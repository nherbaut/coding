"""Browser acceptance coverage for coder guidance, taxonomy browsing and progress."""

import os
import uuid
from copy import deepcopy
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from .test_support import new_study
from .studies import publish_codebook
from .importers import put_document
from .models import Case
from .services import create_session


class CoderUIBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.study = new_study()
        self.category, self.code, self.other = [str(uuid.uuid4()) for _ in range(3)]
        self.book = dict(
            version=1,
            codes=[
                dict(
                    id=self.category,
                    name="Governance",
                    kind="category",
                    parent=None,
                    memo='"Governance" (test fixture, category label).',
                ),
                dict(
                    id=self.code,
                    name="Human review",
                    kind="code",
                    parent=self.category,
                    memo='"Human review" (fixture.txt, line 1).',
                    references=[
                        dict(
                            quote="Human review",
                            source="fixture.txt",
                            location="line 1",
                        )
                    ],
                    rationale="Test-only researcher guidance.",
                ),
                dict(id=self.other, name="Other evidence", kind="code", parent=None),
            ],
        )
        publish_codebook(
            self.study,
            book=deepcopy(self.book),
            expected_revision=self.study.codebook_id,
        )
        self.cases = []
        for name in ("Alpha", "Beta", "Gamma"):
            case = Case.objects.create(study=self.study, key=name.lower(), name=name)
            put_document(
                self.study, name.lower(), "fixture.txt", "Human review", {}, [case]
            )
            self.cases.append(case)
        self.session, self.link = create_session(self.study, "Reader", self.cases)

    def launch(self, playwright):
        options = dict(headless=True)
        if os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
            options["executable_path"] = os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]
        return playwright.chromium.launch(**options)

    def select_passage(self, page):
        page.locator("#document").evaluate(
            """root => {
          const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          const text = walker.nextNode();
          window.getSelection().setBaseAndExtent(text, 0, text, 5);
          root.dispatchEvent(new MouseEvent('mouseup', {bubbles: true}));
        }"""
        )

    def test_laptop_layout_preserves_coding_draft(self):
        from playwright.sync_api import sync_playwright, expect

        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page(viewport=dict(width=1366, height=768))
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + self.link)
            expect(page.locator("#document")).to_have_text("Human review")
            for width, height in [(1366, 768), (1280, 720), (1024, 768)]:
                page.set_viewport_size(dict(width=width, height=height))
                reader = page.locator(".reader").bounding_box()
                canvas = page.locator(".workspace").bounding_box()
                self.assertGreaterEqual(reader["width"], width * .45)
                self.assertGreaterEqual(canvas["height"], height * .65)
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
            page.set_viewport_size(dict(width=1366, height=768))
            self.select_passage(page)
            page.get_by_role("checkbox", name="Human review", exact=True).check()
            page.locator("#memo").fill("Keep this unsaved memo")
            divider = page.locator("#panel-divider")
            divider.focus()
            divider.press("ArrowLeft")
            expect(divider).to_have_attribute("aria-valuenow", "340")
            divider.press("Home")
            expect(divider).to_have_attribute("aria-valuenow", "280")
            box = divider.bounding_box()
            page.mouse.move(box["x"] + 4, box["y"] + 30)
            page.mouse.down()
            page.mouse.move(box["x"] - 40, box["y"] + 30)
            page.mouse.up()
            self.assertGreater(int(divider.get_attribute("aria-valuenow")), 280)
            page.locator("#open-cases").click()
            expect(page.locator("#case-drawer")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("#open-cases")).to_be_focused()
            page.locator("#focus-workspace").click()
            expect(page.locator("body > header")).to_be_hidden()
            expect(page.locator(".codes")).to_be_visible()
            page.locator("#focus-workspace").click()
            page.set_viewport_size(dict(width=390, height=844))
            expect(page.locator(".codes")).to_be_hidden()
            page.locator("#show-codes").click()
            expect(page.locator("#selection")).to_have_text("Human")
            expect(page.locator("#memo")).to_have_value("Keep this unsaved memo")
            expect(page.get_by_role("checkbox", name="Human review", exact=True)).to_be_checked()
            page.locator("#show-document").click()
            expect(page.locator("#document")).to_have_text("Human review")
            page.locator("#show-codes").click()
            page.locator("#save-annotation").click()
            expect(page.locator("#save-status")).to_have_text("All changes saved")
            page.locator("#show-document").click()
            expect(page.locator("#annotations .annotation")).to_have_count(1)
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
            page.set_viewport_size(dict(width=1366, height=768))
            page.screenshot(path="/tmp/coding-laptop-layout.png")
            preferred = divider.get_attribute("aria-valuenow")
            page.reload()
            expect(page.locator("#document")).to_have_text("Human review")
            expect(divider).to_have_attribute("aria-valuenow", preferred)
            page.locator("#case-title").evaluate("node => node.textContent = 'A very long project title '.repeat(12)")
            page.locator("#document-title").evaluate("node => node.textContent = 'A long document title '.repeat(8)")
            page.set_viewport_size(dict(width=1092, height=614))
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 1092)
            self.assertGreaterEqual(page.locator(".workspace").bounding_box()["height"], 614 * .65)

            self.assertFalse(errors)
            browser.close()

    def test_guidance_taxonomy_definitions_and_hidden_code_preservation(self):
        from playwright.sync_api import sync_playwright, expect

        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page(viewport=dict(width=1440, height=1000))
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(self.live_server_url + self.link)
            expect(page.locator('#coding-steps [aria-current="step"]')).to_have_text(
                "Select a passage"
            )
            self.select_passage(page)
            expect(page.locator("#selection")).to_be_visible()
            expect(page.locator("#selection")).to_have_text("Human")
            expect(page.locator('#coding-steps [aria-current="step"]')).to_have_text(
                "Choose codes"
            )
            page.get_by_role(
                "button", name="View definition of Human review", exact=True
            ).click()
            dialog = page.get_by_role("dialog", name="Human review", exact=True)
            expect(dialog).to_contain_text("Governance › Human review")
            expect(dialog).to_contain_text(self.book["codes"][1]["memo"])
            expect(dialog).to_contain_text("fixture.txt")
            expect(dialog).to_contain_text("line 1")
            expect(dialog).to_contain_text("Researcher rationale")
            expect(dialog).to_contain_text("Test-only researcher guidance.")
            page.keyboard.press("Escape")
            expect(page.locator("#selection")).to_have_text("Human")
            page.get_by_role("checkbox", name="Human review", exact=True).check()
            expect(page.locator('#coding-steps [aria-current="step"]')).to_have_text(
                "Save"
            )
            toggle = page.get_by_role("button", name="Toggle Governance", exact=True)
            toggle.focus()
            page.keyboard.press("Enter")
            expect(toggle).to_have_attribute("aria-expanded", "false")
            expect(
                page.get_by_role("checkbox", name="Human review", exact=True)
            ).to_have_count(0)
            page.get_by_label("Find a code").fill("review")
            expect(toggle).to_have_attribute("aria-expanded", "true")
            expect(
                page.get_by_role("checkbox", name="Human review", exact=True)
            ).to_be_checked()
            expect(
                page.get_by_role("checkbox", name="Other evidence", exact=True)
            ).to_have_count(0)
            page.get_by_label("Find a code").fill("no match")
            expect(page.locator("#code-tree .code-row")).to_have_count(0)
            page.get_by_label("Find a code").fill("")
            expect(toggle).to_have_attribute("aria-expanded", "false")
            page.locator("#save-annotation").click()
            expect(page.locator("#annotation-count")).to_have_text("1 saved annotation")
            expect(page.locator(".case-button").first).to_contain_text(
                "1 saved annotation"
            )
            expect(page.locator('#coding-steps [aria-current="step"]')).to_have_text(
                "Select a passage"
            )
            expect(page.locator("#selection")).to_be_hidden()
            # Editing then navigating must retain selected codes hidden by collapse/search.
            page.locator("#annotations").get_by_role(
                "button", name="Edit", exact=True
            ).click()
            page.get_by_label("Find a code").fill("Other")
            page.locator("#open-cases").click()
            page.locator(".case-button").nth(1).click()
            expect(page.locator("#case-title")).to_have_text("Beta")
            saved = page.evaluate("fetch('/api/state/').then(r => r.json())")
            self.assertEqual(
                saved["assignments"][0]["annotations"][0]["codes"], [self.code]
            )
            page.locator("#open-cases").click()
            page.locator(".case-button").first.click()
            expect(page.locator("#case-title")).to_have_text("Alpha")
            page.locator("#annotations").get_by_role(
                "button", name="Delete", exact=True
            ).click()
            expect(page.locator(".case-button").first).to_contain_text(
                "0 saved annotations"
            )
            expect(page.locator("#no-findings")).to_be_enabled()
            saved = page.evaluate("fetch('/api/state/').then(r => r.json())")
            self.assertEqual(saved["codebook"], self.book)
            page.get_by_label("Find a code").fill("")
            page.get_by_role("button", name="Toggle Governance", exact=True).click()
            self.select_passage(page)
            save_rect = page.locator("#save-annotation").bounding_box()
            self.assertLessEqual(save_rect["y"] + save_rect["height"], 1000)
            page.screenshot(path="/tmp/coding-ui-desktop.png", full_page=True)
            page.set_viewport_size(dict(width=390, height=844))
            page.screenshot(path="/tmp/coding-ui-mobile.png", full_page=True)
            self.assertLessEqual(
                page.evaluate("document.documentElement.scrollWidth"), 390
            )
            self.assertFalse(errors)
            browser.close()

    def test_document_flags_and_derived_case_flag(self):
        from playwright.sync_api import sync_playwright, expect
        extra = put_document(self.study, "alpha-second", "Second.txt", "Human review", {}, [self.cases[0]])
        owner = self.session.assignment_set.get(case=self.cases[0])
        owner.documents.add(extra)
        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page()
            page.goto(self.live_server_url + self.link)
            outcome = page.get_by_label("Nothing to code in this document", exact=True)
            outcome.check()
            expect(page.locator("#save-status")).to_have_text("Nothing to code saved")
            expect(page.locator(".case-button.active")).not_to_contain_text("(all documents)")
            page.locator("#open-cases").click()
            page.locator("#files").get_by_role("button", name="Second.txt", exact=True).click()
            expect(outcome).not_to_be_checked()
            expect(outcome).to_be_enabled()
            self.select_passage(page)
            page.get_by_role("checkbox", name="Human review", exact=True).check()
            page.locator("#save-annotation").click()
            expect(page.locator("#annotation-count")).to_have_text("1 saved annotation")
            expect(outcome).to_be_disabled()
            page.locator("#annotations").get_by_role("button", name="Delete", exact=True).click()
            expect(outcome).to_be_enabled()
            outcome.check()
            expect(page.locator("#save-status")).to_have_text("Nothing to code saved")
            expect(page.locator(".case-button.active")).to_contain_text("Nothing to code (all documents)")
            page.reload()
            expect(outcome).to_be_checked()
            outcome.uncheck()
            expect(page.locator("#save-status")).to_have_text("Analysis reopened for coding")
            expect(page.locator(".case-button.active")).not_to_contain_text("(all documents)")
            page.locator("#open-cases").click()
            page.locator("#files").get_by_role("button", name="fixture.txt · Nothing to code", exact=True).click()
            expect(outcome).to_be_checked()
            browser.close()

    def test_progress_next_case_wrap_and_empty_assignments(self):
        from playwright.sync_api import sync_playwright, expect

        _, empty_link = create_session(self.study, "No assignments", [])
        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(self.live_server_url + self.link)
            expect(page.locator("#case-progress")).to_have_text("0 / 3 cases submitted")
            page.locator("#open-cases").click()
            page.locator(".case-button").nth(1).click()
            # Start in the middle; Next case visits Gamma then wraps to Alpha.
            for index, name in enumerate(("Beta", "Gamma", "Alpha"), 1):
                expect(page.locator("#case-title")).to_have_text(name)
                page.locator("#no-findings").check()
                expect(page.locator("#save-status")).to_have_text(
                    "Nothing to code saved"
                )
                expect(page.locator("#case-progress")).to_have_text(
                    f"{index - 1} / 3 cases submitted"
                )
                expect(page.locator("#coding-steps")).to_be_hidden()
                page.locator("#submit-case").click()
                expect(page.locator("#case-progress")).to_have_text(
                    f"{index} / 3 cases submitted"
                )
                expect(page.locator("#case-title")).to_have_text(name)
                badge = page.locator(".case-button.active")
                expect(badge).to_contain_text("Submitted")
                expect(badge).to_contain_text("Nothing to code")
                if index < 3:
                    page.locator("#next-case").click()
            expect(page.locator("#completion-status")).to_have_text(
                "All cases submitted"
            )
            expect(page.locator("#next-case")).to_be_hidden()
            page.locator("#unsubmit-case").click()
            expect(page.locator("#case-progress")).to_have_text("2 / 3 cases submitted")
            expect(page.locator("#completion-status")).to_be_empty()
            page.goto(self.live_server_url + empty_link)
            expect(page.locator("#case-title")).to_have_text("No cases assigned")
            expect(page.locator("#case-progress")).to_have_text("0 / 0 cases submitted")
            expect(page.locator("#submit-case")).to_be_disabled()
            expect(page.locator("#next-case")).to_be_hidden()
            expect(page.locator("#coding-steps")).to_be_hidden()
            self.assertFalse(errors)
            browser.close()
