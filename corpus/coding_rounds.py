"""Create an independent coding round without changing the source research records."""

from copy import deepcopy
import hashlib
import uuid
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from .models import (
    Assignment,
    Case,
    CodingGuideline,
    CodingRound,
    CodingSession,
    Document,
    DocumentVersion,
    ResearchQuestion,
    Study,
    StudyProtocol,
)
from .services import create_session, span, validate_book
from .studies import create_study, publish_codebook


@transaction.atomic
def start_coding_round(
    source_id, owner, *, title, book, request_id, copy_coders=False, description=""
):
    source = Study.objects.select_for_update().get(pk=source_id)
    if not owner.is_active or not owner.is_staff or source.owner_id != owner.pk:
        raise PermissionDenied("Only the study owner can start a new coding round")
    request_id = uuid.UUID(str(request_id))
    existing = CodingRound.objects.filter(pk=request_id).select_related("study").first()
    if existing:
        if existing.source_study_id != source.pk or existing.created_by_id != owner.pk:
            raise PermissionDenied("This creation request belongs to another study")
        return existing.study
    if type(copy_coders) is not bool:
        raise ValueError("Choose whether to recreate private coder assignments")
    book = deepcopy(validate_book(book))
    # Validate corpus evidence before copying. Unknown reference metadata is retained.
    for code in book["codes"]:
        for reference in code.get("references", []):
            if reference.get("type") != "corpus":
                continue
            version = DocumentVersion.objects.filter(
                pk=reference.get("document"),
                document__study=source,
            ).first()
            if (
                not version
                or version.sha256 != reference.get("hash")
                or span(version.text, reference["start"], reference["end"])
                != reference.get("quote")
            ):
                raise ValueError(
                    "Codebook corpus evidence must match a document version in the source study"
                )

    target = create_study(owner, title, description)
    provenance = dict(
        source_study=str(source.pk),
        source_title=source.title,
        source_codebook_revision=source.codebook_id,
        source_instructions_revision=source.instructions_id,
        copied_at=timezone.now().isoformat(),
        cases={},
        documents={},
        document_versions={},
        source_version_details={},
        research_questions={},
        guidelines={},
        coder_sessions={},
        corpus_references=[],
    )
    cases = {}
    for case in source.cases.order_by("pk"):
        copied = Case.objects.create(
            study=target,
            key=case.key,
            name=case.name,
            metadata=deepcopy(case.metadata),
        )
        cases[case.pk] = copied
        provenance["cases"][str(case.pk)] = copied.pk
    documents = {}
    for document in source.documents.order_by("pk"):
        copied = Document.objects.create(
            study=target, key=document.key, name=document.name
        )
        documents[document.pk] = copied.pk
        provenance["documents"][str(document.pk)] = copied.pk
    links = list(
        Document.cases.through.objects.filter(document_id__in=documents).values_list(
            "document_id", "case_id"
        )
    )
    Document.cases.through.objects.bulk_create(
        [
            Document.cases.through(document_id=documents[doc], case_id=cases[case].pk)
            for doc, case in links
        ]
    )
    # Preserve all immutable versions and their order. New assignments use the latest.
    latest_versions = {}
    for version in (
        DocumentVersion.objects.filter(document_id__in=documents)
        .order_by("pk")
        .iterator(chunk_size=1)
    ):
        if hashlib.sha256(version.text.encode("utf-8")).hexdigest() != version.sha256:
            raise ValueError("A source document's text differs from its stored hash")
        copied = DocumentVersion.objects.create(
            document_id=documents[version.document_id],
            text=version.text,
            sha256=version.sha256,
            metadata=deepcopy(version.metadata),
        )
        latest_versions[version.document_id] = copied.pk
        provenance["document_versions"][str(version.pk)] = copied.pk
        provenance["source_version_details"][str(version.pk)] = dict(
            hash=version.sha256,
            created=version.created.isoformat(),
        )
    for code in book["codes"]:
        for index, reference in enumerate(code.get("references", [])):
            if reference.get("type") == "corpus":
                original = reference["document"]
                reference["document"] = provenance["document_versions"][str(original)]
                provenance["corpus_references"].append(
                    dict(
                        code=code["id"],
                        reference=index,
                        source_document=original,
                        document=reference["document"],
                    )
                )
    publish_codebook(
        target,
        book,
        expected_revision=target.codebook_id,
        actor=owner.pk,
        origin="new-coding-round",
    )
    target.refresh_from_db()

    for question in source.research_questions.all():
        copied = ResearchQuestion.objects.create(
            study=target,
            label=question.label,
            text=question.text,
            position=question.position,
        )
        provenance["research_questions"][str(question.pk)] = str(copied.pk)
    for guideline in source.guidelines.prefetch_related("questions"):
        copied = CodingGuideline.objects.create(
            study=target,
            title=guideline.title,
            text=guideline.text,
            position=guideline.position,
        )
        copied.questions.set(
            [
                provenance["research_questions"][str(q.pk)]
                for q in guideline.questions.all()
            ]
        )
        provenance["guidelines"][str(guideline.pk)] = str(copied.pk)
    instructions = deepcopy(source.instructions.content)
    for question in instructions.get("research_questions", []):
        question["id"] = provenance["research_questions"][question["id"]]
    for guideline in instructions.get("guidelines", []):
        guideline["id"] = provenance["guidelines"][guideline["id"]]
        guideline["questions"] = [
            provenance["research_questions"][key]
            for key in guideline.get("questions", [])
        ]
    target.instructions = StudyProtocol.objects.create(
        study=target, created_by=owner, content=instructions
    )
    target.save(update_fields=["instructions"])

    if copy_coders:
        # These rows are built exclusively from the validated, copied case/document
        # graph. Batch creation avoids one query chain per coder/case/document.
        case_versions = {key: [] for key in cases}
        for document_id, case_id in links:
            if document_id in latest_versions:
                case_versions[case_id].append(latest_versions[document_id])
        for coder in CodingSession.objects.filter(
            study=source, deleted_at__isnull=True, admin_user__isnull=True
        ).order_by("pk"):
            assigned = list(
                coder.assignment_set.filter(removed_at__isnull=True).values_list(
                    "case_id", flat=True
                )
            )
            fresh, _ = create_session(target, coder.coder, [], email=coder.email)
            copied_assignments = Assignment.objects.bulk_create(
                [Assignment(session=fresh, case=cases[key]) for key in assigned],
                batch_size=500,
            )
            documents_by_case = {cases[key].pk: case_versions[key] for key in assigned}
            Assignment.documents.through.objects.bulk_create(
                [
                    Assignment.documents.through(
                        assignment_id=item.pk, documentversion_id=version
                    )
                    for item in copied_assignments
                    for version in documents_by_case[item.case_id]
                ],
                batch_size=500,
            )
            provenance["coder_sessions"][str(coder.pk)] = str(fresh.pk)
    binding = source.github if hasattr(source, "github") else None
    if binding:
        provenance["source_repository"] = dict(
            repository=binding.repository,
            branch=binding.branch,
            commit=binding.last_commit,
        )
    CodingRound.objects.create(
        id=request_id,
        study=target,
        source_study=source,
        created_by=owner,
        metadata=provenance,
    )
    return target
