from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class DocumentOutcomeMigrationTests(TransactionTestCase):
    def test_case_declarations_are_inherited_without_rewriting_submissions(self):
        before = [("corpus", "0008_assignment_no_findings")]
        after = [("corpus", "0009_documentnofindings")]
        executor = MigrationExecutor(connection)
        try:
            executor.migrate(before)
            apps = executor.loader.project_state(before).apps
            owner = apps.get_model("auth", "User").objects.create(
                username="migration-owner"
            )
            study = apps.get_model("corpus", "Study").objects.create(
                title="Legacy", owner=owner
            )
            book = apps.get_model("corpus", "SharedCodebook").objects.create(
                study=study, content={"version": 1, "codes": []}
            )
            instructions = apps.get_model("corpus", "StudyProtocol").objects.create(
                study=study, created_by=owner, content={}
            )
            session = apps.get_model("corpus", "CodingSession").objects.create(
                study=study,
                base=book,
                instructions=instructions,
                coder="Legacy coder",
                codebook=book.content,
            )
            case = apps.get_model("corpus", "Case").objects.create(
                study=study, key="case", name="Case"
            )
            assignment = apps.get_model("corpus", "Assignment").objects.create(
                session=session, case=case, no_findings=True
            )
            plain_case = apps.get_model("corpus", "Case").objects.create(
                study=study, key="plain", name="Plain"
            )
            untouched = apps.get_model("corpus", "Assignment").objects.create(
                session=session, case=plain_case
            )
            versions = []
            for i in range(2):
                document = apps.get_model("corpus", "Document").objects.create(
                    study=study, key=str(i), name=str(i)
                )
                version = apps.get_model("corpus", "DocumentVersion").objects.create(
                    document=document, text="Original text", sha256=str(i) * 64
                )
                versions.append(version)
            assignment.documents.set(versions)
            untouched.documents.set(versions)
            snapshot = {
                "no_findings": True,
                "documents": [
                    {"id": v.pk, "key": str(i), "hash": v.sha256}
                    for i, v in enumerate(versions)
                ],
                "annotations": [],
            }
            submitted = apps.get_model("corpus", "Submission").objects.create(
                assignment=assignment, snapshot=snapshot
            )
            executor = MigrationExecutor(connection)
            executor.migrate(after)
            from .models import Assignment, DocumentNoFindings, Submission

            result = Assignment.objects.get(pk=assignment.pk)
            self.assertTrue(result.legacy_case_no_findings)
            self.assertTrue(result.no_findings)
            outcomes = DocumentNoFindings.objects.filter(assignment=result)
            self.assertEqual(outcomes.count(), 2)
            self.assertEqual(
                set(outcomes.values_list("origin", flat=True)), {"legacy_case"}
            )
            self.assertTrue(all(o.recorded_at is None for o in outcomes))
            self.assertFalse(
                DocumentNoFindings.objects.filter(assignment_id=untouched.pk).exists()
            )
            self.assertEqual(Submission.objects.get(pk=submitted.pk).snapshot, snapshot)
        finally:
            executor = MigrationExecutor(connection)
            executor.migrate(executor.loader.graph.leaf_nodes())
