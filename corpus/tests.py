from .test_support import new_study
from .studies import publish_codebook
from copy import deepcopy
import hashlib
import io
import json
import uuid
import zipfile
import yaml
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, Client
from .importers import import_zip, put_document
from .models import (
    Annotation,
    Assignment,
    Case,
    CodingSession,
    DocumentVersion,
    SharedCodebook,
    Submission,
)
from .services import (
    Conflict,
    create_session,
    differences,
    load_book,
    merge_submission,
    span,
    submit,
)


class WorkflowTests(TestCase):

    def setUp(self):
        self.study = new_study()
        self.identity = str(uuid.uuid4())
        self.book = dict(
            version=1,
            codes=[
                dict(
                    id=self.identity,
                    name="Review",
                    kind="code",
                    parent=None,
                    memo="Quoted evidence",
                    references=[],
                )
            ],
        )
        publish_codebook(
            self.study,
            book=self.book,
            expected_revision=(self.study)
            .__class__.objects.get(pk=(self.study).pk)
            .codebook_id,
        )
        self.case = Case.objects.create(key="case", name="Project", study=self.study)
        self.document = put_document(
            self.study,
            "doc",
            "Policy",
            "A😀 human review\n",
            {"source": "AI.md"},
            [self.case],
        )
        self.alice, self.link = create_session(self.study, "Alice", [self.case])
        self.bob, self.bob_link = create_session(self.study, "Bob", [self.case])
        self.assignment = Assignment.objects.get(session=self.alice)
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@example.org", "password"
        )
        self.study.owner = self.admin
        self.study.save(update_fields=["owner"])
        self.client = Client()
        self.enter(self.client, self.link)

    def enter(self, client, link):
        return client.post(
            "/access/exchange/",
            json.dumps({"token": link.split("#")[1]}),
            content_type="application/json",
        )

    def post(self, url, body, client=None):
        return (client or self.client).post(
            url, json.dumps(body), content_type="application/json"
        )

    def annotate(self, **overrides):
        body = dict(
            revision=0,
            codebook_revision=0,
            document=self.document.pk,
            document_hash=self.document.sha256,
            start=1,
            end=3,
            selected_text="😀",
            codes=[self.identity],
            memo="Evidence",
        )
        body.update(overrides)
        return self.post(f"/api/assignments/{self.assignment.pk}/annotations/", body)

    def test_no_findings_is_explicit_private_and_preserved_in_submission(self):
        from .services import reopen_assignment
        from .reporting import capture_report

        url = f"/api/assignments/{self.assignment.pk}/no-findings/"
        initial = self.client.get("/api/state/").json()["assignments"][0]
        self.assertFalse(initial["documents"][0]["no_findings"])
        result = self.post(url, dict(document=self.document.pk, revision=0, no_findings=True))
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["revision"], 1)
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=0, no_findings=False)).status_code, 409)
        self.assertEqual(self.annotate(revision=1).status_code, 409)
        bob_assignment = Assignment.objects.get(session=self.bob)
        self.assertFalse(bob_assignment.document_no_findings.exists())
        self.assertEqual(self.post(
            f"/api/assignments/{bob_assignment.pk}/no-findings/",
            dict(document=self.document.pk, revision=0, no_findings=True),
        ).status_code, 404)
        submission = submit(self.assignment.pk, self.alice.pk, 1)
        self.assertTrue(submission.snapshot["document_outcomes"][0]["no_findings"])
        self.assertEqual(submission.snapshot["annotations"], [])
        for source in ("current", "submitted"):
            report = capture_report(self.study, {"source": source, "coder": str(self.alice.pk)})
            self.assertTrue(report["records"][0]["document_outcomes"][0]["no_findings"])
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=2, no_findings=False)).status_code, 409)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(
            f"/admin/studies/{self.study.pk}/reviews/{submission.pk}/"
        ), "Nothing to code")
        reopen_assignment(self.assignment.pk, self.alice.pk, 2, "coder")
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=3, no_findings=False)).status_code, 200)
        self.assertEqual(self.annotate(revision=4).status_code, 200)
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=5, no_findings=True)).status_code, 409)
        submission.refresh_from_db()
        self.assertTrue(submission.snapshot["document_outcomes"][0]["no_findings"])

    def test_no_findings_requires_boolean_and_active_assignment(self):
        from .services import remove_assignment

        url = f"/api/assignments/{self.assignment.pk}/no-findings/"
        for value in ("true", 1, None, []):
            self.assertEqual(self.post(url, dict(document=self.document.pk, revision=0, no_findings=value)).status_code, 400)
        remove_assignment(self.assignment.pk, 0)
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=1, no_findings=True)).status_code, 404)

    def test_document_outcomes_are_independent_within_a_case(self):
        from .reporting import capture_report
        from .services import reopen_assignment

        other = put_document(self.study, "other", "Other", "Other evidence", {}, [self.case])
        self.assignment.documents.add(other)
        url = f"/api/assignments/{self.assignment.pk}/no-findings/"
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=0, no_findings=True)).status_code, 200)
        self.assertEqual(self.annotate(
            revision=1, document=other.pk, document_hash=other.sha256,
            start=0, end=5, selected_text="Other",
        ).status_code, 200)
        self.assertEqual(self.post(url, dict(document=other.pk, revision=2, no_findings=True)).status_code, 409)
        state = self.client.get("/api/state/").json()["assignments"][0]
        docs = {d["id"]: d for d in state["documents"]}
        self.assertTrue(docs[self.document.pk]["no_findings"])
        self.assertFalse(docs[other.pk]["no_findings"])
        submission = submit(self.assignment.pk, self.alice.pk, 2)
        saved = deepcopy(submission.snapshot)
        self.assertFalse(saved["no_findings"])
        self.assertEqual([o["document"] for o in saved["document_outcomes"]], [self.document.pk])
        self.assertEqual(saved["annotations"][0]["document"], other.pk)
        record = capture_report(self.study, dict(source="submitted", coder=str(self.alice.pk), document="other"))["records"][0]
        self.assertEqual(record["document_outcomes"], [])
        record = capture_report(self.study, dict(source="submitted", coder=str(self.alice.pk), document="doc"))["records"][0]
        self.assertEqual(record["document_outcomes"][0]["document"], self.document.pk)
        reopen_assignment(self.assignment.pk, self.alice.pk, 3, "coder")
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=4, no_findings=False)).status_code, 200)
        self.assertEqual(self.annotate(revision=5).status_code, 200)
        submission.refresh_from_db()
        self.assertEqual(submission.snapshot, saved)

    def test_case_flag_is_derived_from_all_assigned_documents(self):
        from .reporting import capture_report
        other = put_document(self.study, "second", "Second", "Other text", {}, [self.case])
        self.assignment.documents.add(other)
        url = f"/api/assignments/{self.assignment.pk}/no-findings/"
        self.assertFalse(self.assignment.no_findings)
        first = self.post(url, dict(document=self.document.pk, revision=0, no_findings=True))
        self.assertFalse(first.json()["case_no_findings"])
        self.assertFalse(self.assignment.no_findings)
        second = self.post(url, dict(document=other.pk, revision=1, no_findings=True))
        self.assertTrue(second.json()["case_no_findings"])
        self.assertTrue(self.assignment.no_findings)
        state = self.client.get("/api/state/").json()["assignments"][0]
        self.assertTrue(state["no_findings"])
        self.assertTrue(all(d["no_findings"] for d in state["documents"]))
        report = capture_report(self.study, dict(source="current", coder=str(self.alice.pk)))
        self.assertTrue(report["records"][0]["no_findings"])
        self.post(url, dict(document=self.document.pk, revision=2, no_findings=False))
        self.assertFalse(self.assignment.no_findings)
        self.assertFalse(self.client.get("/api/state/").json()["assignments"][0]["no_findings"])
        empty = Case.objects.create(study=self.study, key="empty-case", name="Empty case")
        from .services import assign_case
        self.assertFalse(assign_case(self.alice, empty).no_findings)

    def test_document_is_required_and_must_be_assigned_to_this_case(self):
        url = f"/api/assignments/{self.assignment.pk}/no-findings/"
        self.assertEqual(self.post(url, dict(revision=0, no_findings=True)).status_code, 400)
        other_case = Case.objects.create(study=self.study, key="unassigned", name="Unassigned")
        other = put_document(self.study, "unassigned", "Unassigned", "Other", {}, [other_case])
        self.assertEqual(self.post(url, dict(document=other.pk, revision=0, no_findings=True)).status_code, 404)
        self.assertFalse(self.assignment.document_no_findings.exists())

    def test_legacy_case_declarations_keep_their_provenance(self):
        from .models import DocumentNoFindings
        from .services import snapshot_document_outcomes, reopen_assignment

        first = submit(self.assignment.pk, self.alice.pk, 0)
        old = deepcopy(first.snapshot)
        old.pop("document_outcomes")
        old["no_findings"] = True
        historical = Submission.objects.create(assignment=self.assignment, snapshot=old)
        self.assignment.legacy_case_no_findings = True
        self.assignment.save(update_fields=["legacy_case_no_findings"])
        DocumentNoFindings.objects.create(assignment=self.assignment, document=self.document,
                                         origin="legacy_case", recorded_at=None)
        outcome = self.assignment.document_no_findings.get()
        self.assertEqual(outcome.document_id, self.document.pk)
        self.assertEqual(outcome.origin, "legacy_case")
        self.assertIsNone(outcome.recorded_at)
        historical.refresh_from_db()
        self.assertEqual(historical.snapshot, old)
        self.assertEqual(snapshot_document_outcomes(old)[0]["origin"], "legacy_case")
        self.assertEqual(old, historical.snapshot)
        reopen_assignment(self.assignment.pk, self.alice.pk, 1, "coder")
        url = f"/api/assignments/{self.assignment.pk}/no-findings/"
        self.assertEqual(self.post(url, dict(document=self.document.pk, revision=2, no_findings=False)).status_code, 200)
        self.assertEqual(self.annotate(revision=3).status_code, 200)

    def test_isolation_unicode_overlap_and_stale_save(self):
        self.assertEqual(self.annotate().status_code, 200)
        self.assertEqual(self.annotate().status_code, 409)
        self.assertEqual(
            self.annotate(revision=1, start=0, end=3, selected_text="A😀").status_code,
            200,
        )
        self.assertEqual(Annotation.objects.count(), 2)
        bob = Client()
        self.enter(bob, self.bob_link)
        state = bob.get("/api/state/").json()
        self.assertEqual(state["assignments"][0]["annotations"], [])
        self.assertEqual(
            self.post(
                f"/api/assignments/{self.assignment.pk}/annotations/",
                {"revision": 2},
                bob,
            ).status_code,
            404,
        )
        self.assertEqual(self.annotate(revision=2, start=2).status_code, 400)
        self.assertEqual(
            self.annotate(revision=2, document_hash="wrong").status_code, 400
        )

    def test_submission_locks_snapshot_and_reopen(self):
        self.annotate()
        response = self.post(
            f"/api/assignments/{self.assignment.pk}/submit/", {"revision": 1}
        )
        self.assertEqual(response.status_code, 200)
        submission = Submission.objects.get()
        self.assertEqual(self.annotate(revision=2).status_code, 409)
        book = deepcopy(self.book)
        book["codes"][0]["name"] = "Renamed"
        self.assertEqual(
            self.post("/api/codebook/", {"revision": 0, "codebook": book}).status_code,
            200,
        )
        submission.refresh_from_db()
        self.assertEqual(submission.snapshot["codebook"]["codes"][0]["name"], "Review")
        admin = Client()
        admin.force_login(self.admin)
        self.assertEqual(
            admin.post(
                f"/admin/studies/{self.study.pk}/",
                {"action": "reopen", "assignment": self.assignment.pk},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.annotate(revision=3, codebook_revision=1).status_code, 200
        )
        self.assertEqual(
            self.post(
                f"/api/assignments/{self.assignment.pk}/submit/", {"revision": 4}
            ).status_code,
            200,
        )
        self.assertEqual(Submission.objects.count(), 2)

    def test_revoke_and_csrf(self):
        admin = Client()
        admin.force_login(self.admin)
        admin.post(
            f"/admin/studies/{self.study.pk}/",
            {"action": "revoke", "session": self.alice.pk},
        )
        self.assertEqual(self.client.get("/api/state/").status_code, 404)
        self.assertEqual(self.enter(Client(), self.link).status_code, 404)
        csrf = Client(enforce_csrf_checks=True)
        self.assertEqual(
            csrf.post(
                "/access/exchange/",
                json.dumps({"token": "x"}),
                content_type="application/json",
            ).status_code,
            403,
        )

    def test_frozen_document_versions_yaml_and_references(self):
        changed = put_document(self.study, "doc", "Policy", "New text", {}, [self.case])
        self.assertNotEqual(changed.pk, self.document.pk)
        self.assertEqual(
            list(self.assignment.documents.values_list("pk", flat=True)),
            [self.document.pk],
        )
        exported = self.client.get("/work/codebook.yaml").content.decode()
        from .colors import colored_book

        self.assertEqual(load_book(exported), colored_book(self.book))
        book = deepcopy(self.book)
        book["codes"][0]["references"] = [
            dict(
                type="corpus",
                document=self.document.pk,
                hash=self.document.sha256,
                start=1,
                end=3,
                quote="😀",
            )
        ]
        self.assertEqual(
            self.post("/api/codebook/", {"revision": 0, "codebook": book}).status_code,
            200,
        )
        self.assertEqual(
            self.post("/api/codebook/", {"revision": 0, "codebook": book}).status_code,
            409,
        )
        book["codes"][0]["references"][0]["quote"] = "wrong"
        self.assertEqual(
            self.post("/api/codebook/", {"revision": 1, "codebook": book}).status_code,
            400,
        )

    def test_referenced_concept_deletion_and_archive(self):
        self.annotate()
        self.assertEqual(
            self.post(
                "/api/codebook/", {"revision": 0, "codebook": dict(version=1, codes=[])}
            ).status_code,
            400,
        )
        book = deepcopy(self.book)
        book["codes"][0]["archived"] = True
        self.assertEqual(
            self.post("/api/codebook/", {"revision": 0, "codebook": book}).status_code,
            200,
        )
        annotation = Annotation.objects.get()
        self.assertEqual(
            self.annotate(
                revision=1,
                codebook_revision=1,
                id=str(annotation.pk),
                memo="Archived history",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.annotate(revision=2, codebook_revision=1).status_code, 400
        )

    def make_submission(self, book):
        self.alice.codebook = book
        self.alice.save()
        return submit(self.assignment.pk, self.alice.pk, 0)

    def test_three_way_merge_conflict_mapping_and_idempotency(self):
        proposal = deepcopy(self.book)
        proposal["codes"][0]["name"] = "Alice name"
        extra = str(uuid.uuid4())
        proposal["codes"].append(
            dict(id=extra, name="Extra", kind="code", parent=None, memo="")
        )
        submission = self.make_submission(proposal)
        current = deepcopy(self.book)
        current["codes"][0]["name"] = "Admin name"
        shared = publish_codebook(
            self.study,
            book=current,
            expected_revision=(self.study)
            .__class__.objects.get(pk=(self.study).pk)
            .codebook_id,
        )
        self.assertTrue(
            next(
                (c for c in differences(submission, shared) if c["id"] == self.identity)
            )["conflict"]
        )
        audit = merge_submission(
            submission.pk,
            self.admin,
            shared.pk,
            {
                self.identity: {"action": "reject"},
                extra: {"action": "map", "target": self.identity},
            },
        )
        self.assertEqual(audit.mappings[extra], self.identity)
        self.assertEqual(len(audit.result.content["codes"]), 1)
        with self.assertRaises(Conflict):
            merge_submission(submission.pk, self.admin, audit.result_id, {})
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.codebook, self.book)

    def test_hierarchy_and_duplicate_merge_fail_atomically(self):
        proposal = deepcopy(self.book)
        extra = str(uuid.uuid4())
        proposal["codes"].append(
            dict(id=extra, name="Another", kind="code", parent=None, memo="")
        )
        submission = self.make_submission(proposal)
        current = deepcopy(self.book)
        current["codes"][0]["name"] = "Another"
        shared = publish_codebook(
            self.study,
            book=current,
            expected_revision=(self.study)
            .__class__.objects.get(pk=(self.study).pk)
            .codebook_id,
        )
        count = SharedCodebook.objects.count()
        with self.assertRaises(ValueError):
            merge_submission(
                submission.pk, self.admin, shared.pk, {extra: {"action": "accept"}}
            )
        self.assertEqual(SharedCodebook.objects.count(), count)
        with self.assertRaises(Conflict):
            merge_submission(
                submission.pk, self.admin, shared.pk - 1, {extra: {"action": "reject"}}
            )

    def test_admin_review_exports_and_database_roundtrip(self):
        self.annotate()
        submission = submit(self.assignment.pk, self.alice.pk, 1)
        admin = Client()
        admin.force_login(self.admin)
        self.assertContains(admin.get(f"/admin/studies/{self.study.pk}/"), "Alice")
        self.assertContains(
            admin.get(f"/admin/studies/{self.study.pk}/reviews/{submission.pk}/"),
            "😀",
        )
        self.assertEqual(
            admin.post(
                f"/admin/studies/{self.study.pk}/reviews/{submission.pk}/",
                {"revision": self.alice.base_id},
            ).status_code,
            302,
        )
        result = admin.get(
            f"/admin/studies/{self.study.pk}/exports/submissions/{submission.pk}/"
        ).json()
        self.assertEqual(result["results"][0]["document_hash"], self.document.sha256)
        self.assertEqual(result["results"][0]["shared_codes"], [self.identity])
        self.assertIn(
            "selected_text",
            admin.get(
                f"/admin/studies/{self.study.pk}/exports/submissions/{submission.pk}/?format=csv"
            ).content.decode(),
        )
        self.assertEqual(
            self.client.get(
                f"/admin/studies/{self.study.pk}/reviews/{submission.pk}/"
            ).status_code,
            302,
        )
        stream = io.StringIO()
        call_command("dumpdata", "corpus", stdout=stream)
        self.assertIn(self.document.sha256, stream.getvalue())

    def test_zip_import_is_repeatable(self):
        archive = io.BytesIO()
        manifest = dict(
            version=1,
            cases=[dict(id="other", name="Other")],
            documents=[
                dict(
                    id="other-doc", name="Other text", path="text.txt", cases=["other"]
                )
            ],
        )
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("manifest.yaml", yaml.safe_dump(manifest))
            z.writestr("text.txt", "Hello")
        archive.seek(0)
        import_zip(self.study, archive)
        archive.seek(0)
        import_zip(self.study, archive)
        self.assertEqual(
            DocumentVersion.objects.filter(document__key="other-doc").count(), 1
        )

    def test_codebook_moves_and_deletion_merge(self):
        category = str(uuid.uuid4())
        original = deepcopy(self.book)
        original["codes"].append(
            dict(id=category, name="Group", kind="category", parent=None, memo="")
        )
        base = publish_codebook(
            self.study,
            book=original,
            expected_revision=(self.study)
            .__class__.objects.get(pk=(self.study).pk)
            .codebook_id,
        )
        self.alice.base = base
        self.alice.save()
        proposal = deepcopy(original)
        proposal["codes"][0]["parent"] = category
        submission = self.make_submission(proposal)
        audit = merge_submission(
            submission.pk, self.admin, base.pk, {self.identity: {"action": "accept"}}
        )
        self.assertEqual(audit.result.content["codes"][0]["parent"], category)
        other, link = create_session(self.study, "Next", [self.case])
        a = Assignment.objects.get(session=other)
        other.codebook = deepcopy(other.codebook)
        other.codebook["codes"] = []
        other.save()
        deletion = submit(a.pk, other.pk, 0)
        audit = merge_submission(
            deletion.pk,
            self.admin,
            audit.result_id,
            {c["id"]: {"action": "accept"} for c in other.base.content["codes"]},
        )
        self.assertEqual(audit.result.content["codes"], [])

    def test_invalid_cycle_and_reference_deletion_block_merge(self):
        proposal = deepcopy(self.book)
        proposal["codes"][0]["parent"] = self.identity
        from .services import validate_book

        with self.assertRaises(ValueError):
            validate_book(proposal)
        self.annotate()
        proposal = deepcopy(self.book)
        proposal["codes"] = []
        self.alice.codebook = proposal
        self.alice.save()
        submission = submit(self.assignment.pk, self.alice.pk, 1)
        with self.assertRaises(ValueError):
            merge_submission(
                submission.pk,
                self.admin,
                self.alice.base_id,
                {self.identity: {"action": "accept"}},
            )

    def test_mapping_does_not_move_unaccepted_shared_children(self):
        child, target = (str(uuid.uuid4()), str(uuid.uuid4()))
        original = deepcopy(self.book)
        original["codes"].extend(
            [
                dict(id=child, name="Child", kind="code", parent=self.identity),
                dict(id=target, name="Existing target", kind="code", parent=None),
            ]
        )
        base = publish_codebook(
            self.study,
            book=original,
            expected_revision=(self.study)
            .__class__.objects.get(pk=(self.study).pk)
            .codebook_id,
        )
        self.alice.base = base
        self.alice.save()
        proposal = deepcopy(original)
        proposal["codes"][0]["name"] = "Coder alternative"
        submission = self.make_submission(proposal)
        audit = merge_submission(
            submission.pk,
            self.admin,
            base.pk,
            {self.identity: {"action": "map", "target": target}},
        )
        resulting_child = next(
            (c for c in audit.result.content["codes"] if c["id"] == child)
        )
        self.assertEqual(resulting_child["parent"], self.identity)


from concurrent.futures import ThreadPoolExecutor
from django.db import close_old_connections
from django.test import TransactionTestCase, skipUnlessDBFeature


class ConcurrentSaveTests(TransactionTestCase):

    @skipUnlessDBFeature("has_select_for_update")
    def test_simultaneous_saves_serialize_and_reject_stale_revision(self):
        self.study = new_study()
        identity = str(uuid.uuid4())
        publish_codebook(
            self.study,
            book=dict(version=1, codes=[dict(id=identity, name="Review", kind="code")]),
            expected_revision=(self.study)
            .__class__.objects.get(pk=(self.study).pk)
            .codebook_id,
        )
        case = Case.objects.create(
            key="concurrent", name="Concurrent case", study=self.study
        )
        document = put_document(
            self.study, "concurrent-doc", "Text", "Human review", {}, [case]
        )
        session, link = create_session(self.study, "Coder", [case])
        assignment = Assignment.objects.get(session=session)
        from threading import Barrier

        barrier = Barrier(2)

        def save():
            self.study = new_study()
            close_old_connections()
            client = Client()
            client.post(
                "/access/exchange/",
                json.dumps({"token": link.split("#")[1]}),
                content_type="application/json",
            )
            barrier.wait(timeout=10)
            response = client.post(
                f"/api/assignments/{assignment.pk}/annotations/",
                json.dumps(
                    dict(
                        revision=0,
                        codebook_revision=0,
                        document=document.pk,
                        document_hash=document.sha256,
                        start=0,
                        end=5,
                        selected_text="Human",
                        codes=[identity],
                    )
                ),
                content_type="application/json",
            )
            close_old_connections()
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: save(), range(2)))
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(Annotation.objects.count(), 1)
