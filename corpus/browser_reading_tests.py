"""Acceptance tests for distraction-free reading and reading-position recovery."""

import os
import json
import uuid
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from .test_support import new_study
from .studies import publish_codebook
from .importers import put_document
from .models import Annotation, Case
from .services import create_session, submit


class ReadingBrowserTests(StaticLiveServerTestCase):
    def setUp(self):
        self.study = new_study()
        self.code = str(uuid.uuid4())
        publish_codebook(
            self.study,
            dict(
                version=1,
                codes=[
                    dict(
                        id=self.code,
                        name="Human review",
                        kind="code",
                        parent=None,
                        memo='"Human review" (fixture.md, line 1).',
                    )
                ],
            ),
            expected_revision=self.study.codebook_id,
        )
        self.alpha = Case.objects.create(study=self.study, key="alpha", name="Alpha")
        self.beta = Case.objects.create(study=self.study, key="beta", name="Beta")
        self.empty_case = Case.objects.create(
            study=self.study, key="empty", name="Empty case"
        )
        self.first = put_document(
            self.study,
            "alpha-a",
            "A.md",
            "# Human review\n\n"
            + "\n\n".join(
                f"Paragraph {i}: corpus reading and familiarization."
                for i in range(120)
            ),
            {},
            [self.alpha],
        )
        self.second = put_document(self.study, "alpha-b", "B.txt", "", {}, [self.alpha])
        self.third = put_document(
            self.study, "beta-a", "C.txt", "Another case to read.", {}, [self.beta]
        )
        # Unassigned corpus must never appear in the reader browser.
        hidden = Case.objects.create(
            study=self.study, key="hidden", name="Unassigned case"
        )
        put_document(
            self.study, "secret", "Unassigned.txt", "Not assigned", {}, [hidden]
        )
        self.session, self.link = create_session(
            self.study, "Reader", [self.alpha, self.beta, self.empty_case]
        )
        self.other, self.other_link = create_session(
            self.study, "Other coder", [self.alpha]
        )
        _, self.empty_link = create_session(self.study, "No assignments", [])
        a = self.session.assignment_set.get(case=self.alpha)
        Annotation.objects.create(
            assignment=a,
            document=self.first,
            start=2,
            end=7,
            selected_text="Human",
            codes=[self.code],
            memo="Saved annotation",
        )
        self.submission = submit(a.pk, self.session.pk, 0)
        self.before_snapshot = self.submission.snapshot

    def launch(self, playwright):
        options = dict(headless=True)
        if os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
            options["executable_path"] = os.environ["PLAYWRIGHT_CHROMIUM_EXECUTABLE"]
        return playwright.chromium.launch(**options)

    def settle(self, page):
        # Wait for layout and position restoration, without an arbitrary sleep.
        page.evaluate(
            "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
        )

    def test_markdown_sections_fold_only_in_rendered_reading_mode(self):
        from playwright.sync_api import sync_playwright, expect

        source = (
            "Prelude outside sections.\n\n# Overview\n\nIntroduction.\n\n"
            "## Setup\n\nSetup paragraph.\n\n#### Deep\n\nDeep paragraph.\n\n"
            "## Results\n\nResults paragraph.\n\n# Appendix\n\n"
            "```markdown\n## Not a section\n```\n\nAppendix paragraph.\n\n"
            "## Setup\n\nDuplicate setup paragraph.\n"
        )
        version = put_document(
            self.study, "sections", "Sections.md", source, {}, [self.alpha]
        )
        owner = self.other.assignment_set.get(case=self.alpha)
        owner.documents.add(version)
        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page(viewport=dict(width=1280, height=900))
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(self.live_server_url + self.other_link)
            page.locator("#read-mode").click()
            page.locator("#browse-items").click()
            page.get_by_label("Find an item").fill("Sections.md")
            page.get_by_role("button", name="Sections.md", exact=True).click()
            expect(page.locator("#document .reading-section-toggle")).to_have_count(6)
            expect(
                page.locator("#document").get_by_text(
                    "Prelude outside sections.", exact=True
                )
            ).to_be_visible()
            setup = page.get_by_role(
                "button", name="Collapse section: Setup", exact=True
            ).first
            setup.click()
            expect(
                page.locator("#document").get_by_text("Setup paragraph.", exact=True)
            ).to_be_hidden()
            expect(
                page.locator("#document").get_by_text("Deep paragraph.", exact=True)
            ).to_be_hidden()
            expect(
                page.locator("#document").get_by_text("Results paragraph.", exact=True)
            ).to_be_visible()
            page.get_by_role("button", name="Expand section: Setup", exact=True).focus()
            page.keyboard.press("Enter")
            expect(
                page.locator("#document").get_by_text("Setup paragraph.", exact=True)
            ).to_be_visible()
            page.get_by_role(
                "button", name="Collapse section: Deep", exact=True
            ).click()
            page.get_by_role(
                "button", name="Collapse section: Overview", exact=True
            ).click()
            expect(
                page.locator("#document").get_by_text("Introduction.", exact=True)
            ).to_be_hidden()
            expect(
                page.locator("#document").get_by_text("Results paragraph.", exact=True)
            ).to_be_hidden()
            expect(
                page.locator("#document").get_by_text("Appendix paragraph.", exact=True)
            ).to_be_visible()
            page.get_by_role(
                "button", name="Expand section: Overview", exact=True
            ).click()
            expect(
                page.locator("#document").get_by_text("Deep paragraph.", exact=True)
            ).to_be_hidden()
            page.get_by_role(
                "button", name="Collapse section: Setup", exact=True
            ).last.click()
            page.locator("#code-mode").click()
            expect(page.locator("#document .reading-section-toggle")).to_have_count(0)
            expect(
                page.locator("#document").get_by_text("Deep paragraph.", exact=True)
            ).to_be_visible()
            expect(page.locator("#section-folding-controls")).to_be_hidden()
            # Coding still selects the original source span after a reading-mode fold.
            page.locator("#document").get_by_text(
                "Setup paragraph.", exact=True
            ).evaluate(
                "node => { window.getSelection().selectAllChildren(node); node.dispatchEvent(new MouseEvent('mouseup', {bubbles:true})); }"
            )
            expect(page.locator("#selection")).to_have_text("Setup paragraph.")
            page.get_by_role("checkbox", name="Human review", exact=True).check()
            page.locator("#save-annotation").click()
            expect(page.locator("#annotation-count")).to_have_text("1 saved annotation")
            state = page.evaluate("fetch('/api/state/').then(r=>r.json())")
            saved = next(
                a
                for a in state["assignments"][0]["annotations"]
                if a["document"] == version.pk
            )
            self.assertEqual(source[saved["start"] : saved["end"]], "Setup paragraph.")
            page.locator("#read-mode").click()
            expect(
                page.get_by_role("button", name="Expand section: Deep", exact=True)
            ).to_have_count(1)
            expect(
                page.get_by_role("button", name="Expand section: Setup", exact=True)
            ).to_have_count(1)
            page.locator("#reading-options > summary").click()
            page.get_by_label("Reading view", exact=True).select_option("source")
            expect(page.locator("#document .reading-section-toggle")).to_have_count(0)
            expect(page.locator("#section-folding-controls")).to_be_hidden()
            expect(page.locator("#document")).to_have_text(source)
            page.get_by_label("Reading view", exact=True).select_option("rendered")
            expect(
                page.get_by_role("button", name="Expand section: Deep", exact=True)
            ).to_have_count(1)
            page.locator("#collapse-sections").click()
            expect(
                page.locator('#document .reading-section-toggle[aria-expanded="true"]')
            ).to_have_count(0)
            expect(
                page.locator("#document").get_by_text(
                    "Prelude outside sections.", exact=True
                )
            ).to_be_visible()
            page.locator("#expand-sections").click()
            expect(
                page.locator('#document .reading-section-toggle[aria-expanded="false"]')
            ).to_have_count(0)
            page.get_by_role(
                "button", name="Collapse section: Results", exact=True
            ).click()
            page.reload()
            expect(page.locator("#code-mode")).to_have_attribute("aria-pressed", "true")
            page.locator("#read-mode").click()
            expect(
                page.get_by_role("button", name="Expand section: Results", exact=True)
            ).to_be_visible()
            page.locator("#previous-item").click()
            expect(page.locator("#document-title")).to_have_text("B.txt")
            expect(page.locator("#section-folding-controls")).to_be_hidden()
            page.locator("#next-item").click()
            expect(
                page.get_by_role("button", name="Expand section: Results", exact=True)
            ).to_be_visible()
            page.screenshot(path="/tmp/reading-sections-desktop.png", full_page=True)
            page.set_viewport_size(dict(width=390, height=844))
            page.screenshot(path="/tmp/reading-sections-mobile.png")
            self.assertLessEqual(
                page.evaluate("document.documentElement.scrollWidth"), 390
            )
            self.assertEqual(errors, [])
            browser.close()
        version.refresh_from_db()
        self.assertEqual(version.text, source)

    def test_clean_reading_navigation_and_no_coding_writes(self):
        from playwright.sync_api import sync_playwright, expect

        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page(viewport=dict(width=1440, height=1000))
            errors, writes = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "request",
                lambda r: (
                    writes.append(r.url)
                    if r.method == "POST" and "/api/" in r.url
                    else None
                ),
            )
            page.goto(self.live_server_url + self.link)
            expect(page.locator("#code-mode")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#document mark")).to_have_count(1)
            before = page.evaluate("fetch('/api/state/').then(r=>r.json())")
            page.locator("#read-mode").click()
            expect(page.locator("#read-mode")).to_have_attribute("aria-pressed", "true")
            expect(page.locator(".codes")).to_be_hidden()
            expect(page.locator(".files")).to_be_hidden()
            expect(page.locator("#analysis-outcome")).to_be_hidden()
            expect(page.locator("#submit-case")).to_be_hidden()
            expect(page.get_by_text("Export YAML", exact=True)).to_be_hidden()
            expect(page.locator("#annotations")).to_be_hidden()
            expect(page.locator("#document mark")).to_have_count(0)
            expect(page.locator("#previous-item")).to_be_disabled()
            expect(page.locator("#reading-position")).to_have_text("1 of 3")
            page.locator("#document h1").evaluate(
                "node => { window.getSelection().selectAllChildren(node); node.dispatchEvent(new MouseEvent('mouseup', {bubbles:true})); }"
            )
            self.assertEqual(
                page.evaluate("window.getSelection().toString()"), "Human review"
            )
            expect(page.locator("#selection")).to_be_hidden()
            page.locator("#open-instructions").click()
            expect(page.locator("#instructions-dialog")).to_be_visible()
            page.keyboard.press("Escape")
            page.locator("#browse-items").click()
            expect(
                page.get_by_role("dialog", name="Browse assigned items")
            ).to_be_visible()
            expect(page.locator("#reading-items")).not_to_contain_text("Unassigned")
            page.get_by_label("Find an item").fill("Beta")
            expect(page.locator("#reading-items button")).to_have_count(1)
            page.get_by_role("button", name="C.txt", exact=True).click()
            expect(page.locator("#reading-browser")).to_be_hidden()
            expect(page.locator("#case-title")).to_have_text("Beta")
            expect(page.locator("#reading-position")).to_have_text("3 of 3")
            expect(page.locator("#next-item")).to_be_disabled()
            page.locator("#previous-item").click()
            expect(page.locator("#document-title")).to_have_text("B.txt")
            expect(page.locator("#empty-document")).to_be_visible()
            page.locator("#previous-item").click()
            expect(page.locator("#document-title")).to_have_text("A.md")
            page.locator("#reading-options > summary").click()
            page.get_by_label("Reading view", exact=True).select_option("source")
            expect(page.locator("#document")).to_contain_text("# Human review")
            page.get_by_label("Reading view", exact=True).select_option("rendered")
            page.locator("#browse-items").click()
            page.get_by_label("Find an item").fill("No match")
            expect(page.locator("#reading-items")).to_have_text(
                "No items match your search."
            )
            page.get_by_label("Find an item").fill("Empty case")
            page.get_by_role(
                "button", name="No text documents assigned", exact=True
            ).click()
            expect(page.locator("#document-title")).to_have_text(
                "This case has no text documents."
            )
            page.locator("#next-item").click()
            expect(page.locator("#document-title")).to_have_text("A.md")
            self.settle(page)
            page.screenshot(path="/tmp/reading-mode-desktop.png", full_page=True)
            page.set_viewport_size(dict(width=390, height=844))
            page.screenshot(path="/tmp/reading-mode-mobile.png")
            page.evaluate("window.scrollTo(0, 1800)")
            nav_box = page.locator("#next-item").bounding_box()
            self.assertLess(nav_box["y"] + nav_box["height"], 844)
            self.assertLessEqual(
                page.evaluate("document.documentElement.scrollWidth"), 390
            )
            page.locator("#code-mode").click()
            expect(page.locator("#document mark")).to_have_count(1)
            after = page.evaluate("fetch('/api/state/').then(r=>r.json())")
            self.assertEqual(before, after)
            self.assertEqual(writes, [])
            self.assertEqual(errors, [])
            browser.close()
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.snapshot, self.before_snapshot)

    def test_position_restore_default_mode_and_session_isolation(self):
        from playwright.sync_api import sync_playwright, expect

        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page(viewport=dict(width=1280, height=850))
            page.goto(self.live_server_url + self.link)
            page.locator("#read-mode").click()
            self.settle(page)
            page.locator(".reader").evaluate(
                "r => r.scrollTop = (r.scrollHeight-r.clientHeight)*0.55"
            )
            # Mode switch flushes the current position even before scroll debounce fires.
            page.locator("#code-mode").click()
            page.locator("#read-mode").click()
            self.settle(page)
            progress = page.locator(".reader").evaluate(
                "r=>r.scrollTop/(r.scrollHeight-r.clientHeight)"
            )
            self.assertAlmostEqual(progress, 0.55, delta=0.025)
            page.locator("#next-item").click()
            page.locator("#previous-item").click()
            self.settle(page)
            self.assertAlmostEqual(
                page.locator(".reader").evaluate(
                    "r=>r.scrollTop/(r.scrollHeight-r.clientHeight)"
                ),
                0.55,
                delta=0.025,
            )
            page.reload()
            expect(page.locator("#code-mode")).to_have_attribute("aria-pressed", "true")
            page.locator("#read-mode").click()
            self.settle(page)
            self.assertAlmostEqual(
                page.locator(".reader").evaluate(
                    "r=>r.scrollTop/(r.scrollHeight-r.clientHeight)"
                ),
                0.55,
                delta=0.025,
            )
            page.locator("#next-item").click()
            page.reload()
            expect(page.locator("#document-title")).to_have_text("B.txt")
            page.goto(self.live_server_url + self.other_link)
            expect(page.locator("#document-title")).to_have_text("A.md")
            keys = page.evaluate(
                "Object.keys(localStorage).filter(k=>k.startsWith('corpus-reading:'))"
            )
            self.assertEqual(len(keys), 2)
            page.goto(self.live_server_url + self.empty_link)
            page.locator("#read-mode").click()
            expect(page.locator("#reading-position")).to_have_text("0 of 0")
            expect(page.locator("#browse-items")).to_be_disabled()
            expect(page.locator("#next-item")).to_be_disabled()
            browser.close()

    def test_existing_edit_is_saved_before_reading_and_invalid_history_is_ignored(self):
        from playwright.sync_api import sync_playwright, expect

        owner = self.other.assignment_set.get(case=self.alpha)
        annotation = Annotation.objects.create(
            assignment=owner,
            document=self.first,
            start=2,
            end=7,
            selected_text="Human",
            codes=[self.code],
            memo="Original memo",
        )
        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page()
            page.add_init_script(
                """localStorage.setItem(%s, JSON.stringify({
                last: {assignment: -1, document: -1},
                positions: {%s: {hash: 'stale-hash', progress: 0.9, formatted: false}}
            }));"""
                % (
                    json.dumps("corpus-reading:" + str(self.other.pk)),
                    json.dumps(f"{owner.pk}:{self.first.pk}"),
                )
            )
            page.goto(self.live_server_url + self.other_link)
            expect(page.locator("#document-title")).to_have_text("A.md")
            expect(page.locator("#document-view")).to_have_value("rendered")
            page.locator("#annotations").get_by_role(
                "button", name="Edit", exact=True
            ).click()
            page.get_by_label("Annotation memo", exact=True).fill("Revised memo")
            page.locator("#read-mode").click()
            expect(page.locator("#read-mode")).to_have_attribute("aria-pressed", "true")
            state = page.evaluate("fetch('/api/state/').then(r=>r.json())")
            self.assertEqual(
                state["assignments"][0]["annotations"][0]["memo"], "Revised memo"
            )
            expect(page.locator("#document mark")).to_have_count(0)
            page.locator("#code-mode").click()
            expect(page.locator("#annotations")).to_contain_text("Revised memo")
            browser.close()
        annotation.refresh_from_db()
        self.assertEqual(annotation.memo, "Revised memo")

    def test_storage_failures_and_unsaved_draft_cancellation(self):
        from playwright.sync_api import sync_playwright, expect

        with sync_playwright() as playwright:
            browser = self.launch(playwright)
            page = browser.new_page()
            page.add_init_script(
                """Object.defineProperty(window, 'localStorage', { get() { throw new Error('Storage disabled'); } });"""
            )
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(self.live_server_url + self.other_link)
            expect(page.locator("#code-mode")).to_have_attribute("aria-pressed", "true")
            page.locator("#document h1").evaluate(
                "node => { window.getSelection().selectAllChildren(node); node.dispatchEvent(new MouseEvent('mouseup',{bubbles:true})); }"
            )
            expect(page.locator("#selection")).to_be_visible()
            page.once("dialog", lambda d: d.dismiss())
            page.locator("#read-mode").click()
            expect(page.locator("#code-mode")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#selection")).to_be_visible()
            page.once("dialog", lambda d: d.accept())
            page.locator("#read-mode").click()
            expect(page.locator("#read-mode")).to_have_attribute("aria-pressed", "true")
            page.locator("#next-item").click()
            expect(page.locator("#document-title")).to_have_text("B.txt")
            page.reload()
            expect(page.locator("#document-title")).to_have_text("A.md")
            self.assertEqual(errors, [])
            browser.close()
