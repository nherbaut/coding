"""Owner-initiated, repeat-safe creation of a fresh study from an existing corpus."""

import uuid
import yaml
from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods
from .coding_rounds import start_coding_round
from .models import CodingRound, CodingSession, DocumentVersion
from .permissions import admin_required
from .services import Conflict, load_book
from .studies import get_study

TOKEN_SALT = "corpus.new-coding-round"


class NewCodingRoundForm(forms.Form):
    title = forms.CharField(label="New study title", max_length=200)
    description = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    codebook_mode = forms.ChoiceField(
        label="New codebook",
        choices=[
            ("upload", "Upload a new YAML codebook"),
            ("empty", "Start with an empty codebook"),
        ],
    )
    codebook = forms.FileField(
        label="Codebook YAML (required when uploading)",
        required=False,
        widget=forms.ClearableFileInput(attrs={"accept": ".yaml,.yml"}),
    )
    copy_coders = forms.BooleanField(
        label="Recreate active private coder assignments", required=False, initial=True
    )
    creation_request = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, source, user, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.source, self.user = source, user
        if not self.is_bound:
            self.initial.update(
                title=f"{source.title[:180]} · New coding round",
                description=source.description,
                creation_request=signing.dumps(
                    dict(
                        id=str(uuid.uuid4()),
                        source=str(source.pk),
                        owner=user.pk,
                    ),
                    salt=TOKEN_SALT,
                ),
            )

    def clean_creation_request(self):
        try:
            token = signing.loads(
                self.cleaned_data["creation_request"], salt=TOKEN_SALT, max_age=86400
            )
            if token["source"] != str(self.source.pk) or token["owner"] != self.user.pk:
                raise ValueError()
            return uuid.UUID(token["id"])
        except (signing.BadSignature, KeyError, TypeError, ValueError):
            raise forms.ValidationError(
                "This creation form expired or belongs to another study. Reload the page and try again."
            ) from None

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("codebook_mode") == "empty":
            cleaned["book"] = {"version": 1, "codes": []}
        elif cleaned.get("codebook_mode") == "upload":
            upload = cleaned.get("codebook")
            if not upload:
                self.add_error(
                    "codebook",
                    "Choose the new codebook YAML, or select an empty codebook.",
                )
            elif upload.size > 5 * 1024 * 1024:
                self.add_error("codebook", "The codebook must be no larger than 5 MB.")
            else:
                try:
                    cleaned["book"] = load_book(upload.read().decode("utf-8-sig"))
                except (ValueError, TypeError, KeyError, yaml.YAMLError) as error:
                    self.add_error("codebook", f"Invalid codebook: {error}")
        return cleaned


@admin_required
@require_http_methods(["GET", "POST"])
def new_coding_round(request, study_id):
    source = get_study(request.user, study_id, owner=True)
    form = NewCodingRoundForm(
        request.POST if request.method == "POST" else None,
        request.FILES or None,
        source=source,
        user=request.user,
    )
    if request.method == "POST" and form.is_valid():
        try:
            target = start_coding_round(
                source.pk,
                request.user,
                title=form.cleaned_data["title"],
                description=form.cleaned_data["description"],
                book=form.cleaned_data["book"],
                copy_coders=form.cleaned_data["copy_coders"],
                request_id=form.cleaned_data["creation_request"],
            )
        except (ValueError, KeyError, TypeError, ValidationError, Conflict) as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request,
                "New coding round created. Previous coding remains in the original study. No invitations were sent.",
            )
            return redirect("dashboard", study_id=target.pk)
    return render(
        request,
        "corpus/new_coding_round.html",
        dict(
            study=source,
            form=form,
            counts=dict(
                cases=source.cases.count(),
                documents=source.documents.count(),
                versions=DocumentVersion.objects.filter(document__study=source).count(),
                coders=CodingSession.objects.filter(
                    study=source, deleted_at__isnull=True, admin_user__isnull=True
                ).count(),
            ),
            github_backed=hasattr(source, "github"),
        ),
        status=400 if request.method == "POST" else 200,
    )


@admin_required
@require_GET
def round_provenance(request, study_id):
    study = get_study(request.user, study_id)
    origin = get_object_or_404(
        CodingRound.objects.select_related("created_by"), study=study
    )
    response = JsonResponse(
        dict(
            version=1,
            study=str(study.pk),
            round=str(origin.pk),
            created=origin.created.isoformat(),
            created_by=origin.created_by.username,
            provenance=origin.metadata,
        ),
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )
    response["Content-Disposition"] = (
        f'attachment; filename="coding-round-{study.pk}.json"'
    )
    return response
