from copy import deepcopy
import hashlib
import uuid
from unittest.mock import patch
import yaml
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from . import models as m
from .coding_rounds import start_coding_round
from .importers import put_document
from .reporting import capture_report
from .services import create_session, delete_coder_session, remove_assignment, submit
from .studies import create_study, publish_codebook, publish_instructions
from .study_deletion import delete_study


@override_settings(CASE_EMAIL_ENABLED=False)
class CodingRoundTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user("owner", is_staff=True)
        self.member = User.objects.create_user("member", is_staff=True)
        self.outsider = User.objects.create_user("outsider", is_staff=True)
        self.source = create_study(self.owner, "Original round", "Research description")
        self.source.notification_emails = ["research@example.org"]
        self.source.save(update_fields=["notification_emails"])
        m.StudyAdmin.objects.create(
            study=self.source, user=self.member, granted_by=self.owner
        )
        self.first = m.Case.objects.create(
            study=self.source,
            key="alpha",
            name="Alpha",
            metadata={"source": "original case", "custom": [1, 2]},
        )
        self.second = m.Case.objects.create(study=self.source, key="beta", name="Beta")
        self.empty = m.Case.objects.create(
            study=self.source, key="empty", name="No texts"
        )
        self.old = put_document(
            self.source,
            "doc",
            "Policy.md",
            "Old 😀 corpus\r\n",
            {"url": "https://example.org/policy", "original": True},
            [self.first, self.second],
        )
        self.current = put_document(
            self.source,
            "doc",
            "Policy.md",
            "Current 😀 corpus\r\n",
            {"notes": "Current version", "bibliography": {"retain": "verbatim"}},
            [self.first, self.second],
        )
        self.blank = put_document(
            self.source, "empty", "Empty.txt", "", {}, [self.second]
        )
        self.code = str(uuid.uuid4())
        self.old_book = dict(
            version=1,
            codes=[dict(id=self.code, name="Old code", kind="code", parent=None)],
        )
        publish_codebook(
            self.source, self.old_book, expected_revision=self.source.codebook_id
        )
        self.question = m.ResearchQuestion.objects.create(
            study=self.source, label="RQ1", text="What does the corpus say?", position=2
        )
        self.guideline = m.CodingGuideline.objects.create(
            study=self.source,
            title="Read first",
            text="Read all documents.",
            position=3,
        )
        self.guideline.questions.add(self.question)
        publish_instructions(self.source, self.owner)
        self.source.refresh_from_db()
        self.coder, self.old_link = create_session(
            self.source, "Alice", [self.first, self.second], "alice@example.org"
        )
        assignment = self.coder.assignment_set.get(case=self.first)
        # Earlier requests may be pinned to an earlier version of the corpus.
        assignment.documents.set([self.old])
        m.Annotation.objects.create(
            assignment=assignment,
            document=self.old,
            start=0,
            end=3,
            selected_text="Old",
            codes=[self.code],
            memo="Original coding",
        )
        self.submission = submit(assignment.pk, self.coder.pk, 0)
        self.snapshot = deepcopy(self.submission.snapshot)
        m.DocumentNoFindings.objects.create(
            assignment=self.coder.assignment_set.get(case=self.second),
            document=self.blank,
        )
        m.CodingReport.objects.create(
            study=self.source,
            name="Old evidence",
            created_by=self.owner,
            payload={"original": "unchanged"},
        )
        self.deleted, _ = create_session(self.source, "Archived coder", [self.first])
        delete_coder_session(self.deleted.pk)
        self.removed, _ = create_session(self.source, "Removed case", [self.first])
        remove_assignment(self.removed.assignment_set.get().pk, 0)
        self.admin_session = m.CodingSession.objects.create(
            study=self.source,
            admin_user=self.owner,
            base=self.source.codebook,
            instructions=self.source.instructions,
            codebook=self.source.codebook.content,
            coder="Admin",
        )
        self.new_code = str(uuid.uuid4())
        self.book = dict(
            version=1,
            provenance={
                "bibliography": {"entry": "Keep this record"},
                "taxonomy": "new taxonomy",
            },
            codes=[
                dict(
                    id=self.new_code,
                    name="New code",
                    kind="code",
                    parent=None,
                    memo='"Old" (Policy.md, UTF-16 offsets 0–3).',
                    references=[
                        dict(
                            type="corpus",
                            document=self.old.pk,
                            hash=self.old.sha256,
                            start=0,
                            end=3,
                            quote="Old",
                            custom="preserve",
                        ),
                        dict(type="bibliography", key="reference", location="p. 7"),
                    ],
                    rationale="Researcher interpretation",
                    taxonomy={"provisional": True},
                )
            ],
        )
        self.url = reverse("new-coding-round", args=[self.source.pk])
        self.client.force_login(self.owner)

    def start(self, **overrides):
        args = dict(
            title="Round 2",
            description="New description",
            book=deepcopy(self.book),
            request_id=uuid.uuid4(),
            copy_coders=True,
        )
        args.update(overrides)
        return start_coding_round(self.source.pk, self.owner, **args)

    def test_round_preserves_corpus_and_provenance_but_resets_all_coding(self):
        original_book = deepcopy(self.book)
        target = self.start()
        self.assertNotEqual(target.pk, self.source.pk)
        self.assertEqual(self.book, original_book)
        self.assertEqual(target.owner, self.owner)
        self.assertFalse(target.admins.exists())
        self.assertEqual(target.notification_emails, [])
        self.assertFalse(m.GitHubStudy.objects.filter(study=target).exists())
        origin = target.round_origin
        self.assertEqual(origin.source_study, self.source)
        self.assertEqual(
            origin.metadata["source_codebook_revision"], self.source.codebook_id
        )
        self.assertEqual(
            list(target.cases.order_by("key").values("key", "name", "metadata")),
            list(self.source.cases.order_by("key").values("key", "name", "metadata")),
        )
        copied_doc = target.documents.get(key="doc")
        self.assertEqual(
            set(copied_doc.cases.values_list("key", flat=True)), {"alpha", "beta"}
        )
        versions = list(copied_doc.documentversion_set.order_by("pk"))
        self.assertEqual(
            [(v.text, v.sha256, v.metadata) for v in versions],
            [(v.text, v.sha256, v.metadata) for v in [self.old, self.current]],
        )
        self.assertEqual(
            versions[-1].sha256, hashlib.sha256(self.current.text.encode()).hexdigest()
        )
        copied_book = deepcopy(target.codebook.content)
        reference = copied_book["codes"][0]["references"][0]
        self.assertEqual(reference["document"], versions[0].pk)
        reference["document"] = self.old.pk
        self.assertEqual(copied_book, self.book)
        self.assertEqual(
            origin.metadata["corpus_references"][0]["source_document"], self.old.pk
        )
        new_question = target.research_questions.get()
        new_guideline = target.guidelines.get()
        self.assertNotEqual(new_question.pk, self.question.pk)
        self.assertEqual(list(new_guideline.questions.all()), [new_question])
        self.assertEqual(
            target.instructions.content["research_questions"][0]["text"],
            self.question.text,
        )
        self.assertEqual(
            target.instructions.content["guidelines"][0]["questions"],
            [str(new_question.pk)],
        )
        self.assertEqual(
            target.coder_sessions.count(), 2
        )  # Alice and the still-active request without cases.
        self.assertFalse(
            target.coder_sessions.filter(admin_user__isnull=False).exists()
        )
        alice = target.coder_sessions.get(coder="Alice")
        self.assertEqual(alice.email, self.coder.email)
        self.assertNotEqual(alice.token_hash, self.coder.token_hash)
        self.assertEqual(alice.codebook, target.codebook.content)
        self.assertEqual(alice.instructions, target.instructions)
        a = alice.assignment_set.get(case__key="alpha")
        self.assertEqual(list(a.documents.all()), [versions[-1]])
        self.assertFalse(a.locked)
        self.assertEqual(a.revision, 0)
        self.assertFalse(a.no_findings)
        self.assertFalse(
            m.Annotation.objects.filter(assignment__session__study=target).exists()
        )
        self.assertFalse(
            m.DocumentNoFindings.objects.filter(
                assignment__session__study=target
            ).exists()
        )
        self.assertFalse(
            m.Submission.objects.filter(assignment__session__study=target).exists()
        )
        self.assertFalse(target.reports.exists())
        self.assertFalse(
            m.InvitationEmail.objects.filter(session__study=target).exists()
        )
        self.assertFalse(
            target.coder_sessions.get(coder="Removed case").assignment_set.exists()
        )
        report = capture_report(target, {"source": "submitted"})
        self.assertEqual(report["records"], [])
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.snapshot, self.snapshot)
        self.assertEqual(
            m.CodingReport.objects.get(study=self.source).payload,
            {"original": "unchanged"},
        )
        self.coder.refresh_from_db()
        self.assertIsNone(self.coder.deleted_at)
        self.assertTrue(self.coder.token_hash)

    def test_empty_book_no_coder_copy_and_repeat_safety(self):
        request_id = uuid.uuid4()
        target = self.start(
            book={"version": 1, "codes": []}, copy_coders=False, request_id=request_id
        )
        self.assertEqual(target.codebook.content, {"version": 1, "codes": []})
        self.assertFalse(target.coder_sessions.exists())
        second = self.start(request_id=request_id)
        self.assertEqual(target.pk, second.pk)
        self.assertEqual(
            m.CodingRound.objects.filter(source_study=self.source).count(), 1
        )

    def test_invalid_evidence_and_mid_copy_failure_leave_no_partial_round(self):
        before = m.Study.objects.count()
        bad = deepcopy(self.book)
        bad["codes"][0]["references"][0]["quote"] = "Incorrect"
        with self.assertRaisesMessage(ValueError, "corpus evidence"):
            self.start(book=bad)
        self.assertEqual(m.Study.objects.count(), before)
        with patch(
            "corpus.coding_rounds.publish_codebook",
            side_effect=ValueError("publication failed"),
        ):
            with self.assertRaisesMessage(ValueError, "publication failed"):
                self.start()
        self.assertEqual(m.Study.objects.count(), before)
        self.assertFalse(m.CodingRound.objects.exists())

    def form_post(self, token, **extra):
        data = dict(
            title="UI round",
            description="",
            creation_request=token,
            codebook_mode="empty",
        )
        data.update(extra)
        return self.client.post(self.url, data)

    def test_ui_permissions_csrf_upload_validation_and_idempotency(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Previous coding remains in the original study")
        token = response.context["form"].initial["creation_request"]
        for user in (self.member, self.outsider):
            self.client.force_login(user)
            self.assertIn(self.client.get(self.url).status_code, [403, 404])
            self.assertIn(self.form_post(token).status_code, [403, 404])
        self.client.force_login(self.owner)
        self.assertEqual(self.form_post("forged-token").status_code, 400)
        missing = self.form_post(token, codebook_mode="upload")
        self.assertEqual(missing.status_code, 400)
        self.assertContains(missing, "Choose the new codebook YAML", status_code=400)
        invalid = self.form_post(
            token,
            codebook_mode="upload",
            codebook=SimpleUploadedFile("bad.yaml", b"not: a codebook"),
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertFalse(m.CodingRound.objects.exists())
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.owner)
        self.assertEqual(
            secure.post(self.url, dict(creation_request=token)).status_code, 403
        )
        response = self.form_post(
            token,
            codebook_mode="upload",
            copy_coders="on",
            codebook=SimpleUploadedFile(
                "book.yaml", yaml.safe_dump(self.book).encode()
            ),
        )
        self.assertEqual(response.status_code, 302)
        target = m.CodingRound.objects.get().study
        self.assertEqual(response.url, reverse("dashboard", args=[target.pk]))
        self.assertEqual(self.form_post(token).url, response.url)
        self.assertEqual(m.CodingRound.objects.count(), 1)
        self.assertContains(self.client.get(response.url), "Download copy provenance")
        download = self.client.get(reverse("round-provenance", args=[target.pk]))
        self.assertEqual(
            download.json()["provenance"]["source_study"], str(self.source.pk)
        )
        self.assertNotContains(download, self.coder.token_hash)
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.get(reverse("round-provenance", args=[target.pk])).status_code,
            404,
        )

    def test_deleting_source_keeps_new_round_and_lineage(self):
        target = self.start(copy_coders=False)
        delete_study(self.source.pk, self.owner, self.source.title)
        target.refresh_from_db()
        self.assertEqual(
            target.round_origin.metadata["source_study"], str(self.source.pk)
        )
        self.assertIsNone(target.round_origin.source_study_id)
        self.assertEqual(target.documents.get(key="doc").documentversion_set.count(), 2)
        self.assertEqual(
            self.client.get(reverse("dashboard", args=[target.pk])).status_code, 200
        )

    def test_github_source_is_not_rebound_or_modified(self):
        from .github_sync import import_study, export_files
        from .test_github_sync import fixture_files, file_tree, FakeGit

        files, _ = fixture_files()
        client = FakeGit(files)
        source = import_study(
            self.owner,
            dict(id=785, full_name="research/old-round"),
            "main",
            7,
            client.head("", ""),
            files,
            file_tree(files),
            "Repository round",
        )
        before = export_files(source.github)
        events = source.github.events.count()
        target = start_coding_round(
            source.pk,
            self.owner,
            title="Local next round",
            book={"version": 1, "codes": []},
            request_id=uuid.uuid4(),
        )
        self.assertFalse(m.GitHubStudy.objects.filter(study=target).exists())
        self.assertEqual(export_files(source.github), before)
        self.assertEqual(source.github.events.count(), events)
        self.assertEqual(
            target.round_origin.metadata["source_repository"]["repository"],
            "research/old-round",
        )
        self.assertContains(
            self.client.get(reverse("new-coding-round", args=[source.pk])),
            "without a GitHub connection",
        )

    def test_round_metadata_is_immutable_and_destination_can_be_deleted(self):
        target = self.start(copy_coders=False)
        origin = target.round_origin
        with self.assertRaisesMessage(ValueError, "immutable"):
            origin.save()
        delete_study(target.pk, self.owner, target.title)
        self.assertFalse(m.CodingRound.objects.filter(pk=origin.pk).exists())
        self.assertTrue(m.Study.objects.filter(pk=self.source.pk).exists())
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.snapshot, self.snapshot)

    def test_direct_service_is_owner_only(self):
        from django.core.exceptions import PermissionDenied

        with self.assertRaises(PermissionDenied):
            start_coding_round(
                self.source.pk,
                self.member,
                title="Forbidden",
                book=self.book,
                request_id=uuid.uuid4(),
            )
        self.assertFalse(m.CodingRound.objects.exists())
