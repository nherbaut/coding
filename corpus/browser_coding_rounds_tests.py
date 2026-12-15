"""Owner creates a fresh coding round through the actual browser form."""

import os
import uuid
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from . import models as m
from .importers import put_document
from .services import create_session, submit
from .studies import create_study, publish_codebook


class CodingRoundBrowserTests(StaticLiveServerTestCase):
    def test_new_round_with_fresh_coder_and_preserved_source(self):
        from playwright.sync_api import sync_playwright, expect

        owner = get_user_model().objects.create_user(
            "round-owner", password="test-password", is_staff=True
        )
        source = create_study(owner, "Original round")
        code = str(uuid.uuid4())
        publish_codebook(
            source,
            dict(
                version=1,
                codes=[
                    dict(id=code, kind="code", name="Original concept", parent=None)
                ],
            ),
            expected_revision=source.codebook_id,
        )
        case = m.Case.objects.create(study=source, key="case", name="Research case")
        version = put_document(
            source,
            "policy",
            "Policy.md",
            "# Original corpus\n\nRead this exact text.\n",
            {"url": "https://example.org/policy"},
            [case],
        )
        coder, _ = create_session(source, "Alice", [case], email="alice@example.org")
        assignment = coder.assignment_set.get()
        m.Annotation.objects.create(
            assignment=assignment,
            document=version,
            start=2,
            end=10,
            selected_text="Original",
            codes=[code],
        )
        snapshot = submit(assignment.pk, coder.pk, 0).snapshot
        with sync_playwright() as playwright:
            options = dict(headless=True)
            if os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
                options["executable_path"] = os.environ[
                    "PLAYWRIGHT_CHROMIUM_EXECUTABLE"
                ]
            browser = playwright.chromium.launch(**options)
            page = browser.new_page(viewport=dict(width=1440, height=1000))
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(self.live_server_url + f"/admin/studies/{source.pk}/settings/")
            page.get_by_label("Username:", exact=True).fill("round-owner")
            page.get_by_label("Password:", exact=True).fill("test-password")
            page.get_by_role("button", name="Log in", exact=True).click()
            page.get_by_role(
                "link", name="Start a new coding round…", exact=True
            ).click()
            expect(
                page.get_by_role("heading", name="Start a new coding round", exact=True)
            ).to_be_visible()
            page.get_by_label("New study title", exact=True).fill(
                "Round 2 — Fresh coding"
            )
            page.get_by_label("New codebook", exact=True).select_option("empty")
            expect(
                page.get_by_label(
                    "Recreate active private coder assignments", exact=True
                )
            ).to_be_checked()
            page.screenshot(path="/tmp/new-coding-round-desktop.png", full_page=True)
            page.set_viewport_size(dict(width=390, height=844))
            page.screenshot(path="/tmp/new-coding-round-mobile.png", full_page=True)
            self.assertLessEqual(
                page.evaluate("document.documentElement.scrollWidth"), 390
            )
            page.set_viewport_size(dict(width=1440, height=1000))
            page.get_by_role(
                "button", name="Create new coding round", exact=True
            ).click()
            expect(
                page.get_by_role("heading", name="Round 2 — Fresh coding", exact=True)
            ).to_be_visible()
            expect(
                page.get_by_text("No invitations were sent.", exact=False)
            ).to_be_visible()
            expect(
                page.get_by_role("link", name="Download copy provenance", exact=True)
            ).to_be_visible()
            expect(page.locator(".session").filter(has_text="Alice")).to_be_visible()
            page.get_by_role("link", name="Code full corpus", exact=True).click()
            expect(page.locator("#case-title")).to_have_text("Research case")
            expect(page.locator("#document")).to_contain_text("Read this exact text.")
            expect(page.locator("#annotation-count")).to_have_text(
                "0 saved annotations"
            )
            expect(page.locator("#code-tree .code-row")).to_have_count(0)
            self.assertEqual(errors, [])
            browser.close()
        target = m.Study.objects.get(title="Round 2 — Fresh coding")
        self.assertEqual(target.codebook.content, {"version": 1, "codes": []})
        self.assertEqual(target.coder_sessions.get(admin_user=None).coder, "Alice")
        self.assertFalse(
            m.Annotation.objects.filter(assignment__session__study=target).exists()
        )
        self.assertEqual(
            m.Submission.objects.get(assignment=assignment).snapshot, snapshot
        )
        self.assertEqual(
            m.DocumentVersion.objects.get(document__study=target).text, version.text
        )
