# Collaborative corpus coding

Self-hosted Django/PostgreSQL application for text coding, shared codebooks and reproducible coding reports. Administrators authenticate through Authelia using the LDAP group `coding-admins`. Coders enter through private links.

## Roles and study access

- **Owner**: the admin who creates a study. Owners can invite and revoke other study admins.
- **Admin**: any authenticated member of `coding-admins`. They can create studies, and manage studies they own or have accepted an invitation to administer.
- **Coder**: a private-link session within one study. Coders see only assigned cases, their annotations and their personal codebook.

LDAP group membership does not grant access to every study. Study access is checked on each administrator request. Invitations name the LDAP username; the invitee must sign in through Authelia and explicitly accept on **My studies**. Optional invitation email contains a sign-in link, not an authentication token. Only owners can grant or revoke study admin rights. Revoking membership removes access on the next request. Losing the LDAP group blocks application admin access independently of study membership.

Each study contains one shared codebook with published revisions, cases and immutable text versions, research questions, coding guidelines, coder sessions, submissions, reviews, reports and archives. Case/document keys are unique within their study. Texts may belong to several cases in that study. Cross-study assignments, corpus links and revisions are rejected.

## Study workflow

1. Sign in and create a study on **My studies**.
2. Add research questions and coding guidelines in **Questions and guidelines**. Both have explicit ordering, and guidelines can be associated with questions. Saving publishes a combined instructions revision.
3. Create cases and add UTF-8 text/Markdown files or pasted text in **Cases and texts**, or import a corpus ZIP from the study overview.
4. Import a YAML codebook in the study overview. Code memos, structured references and researcher rationale remain separate.
5. Create coder sessions and assign cases. An optional coder email queues a private link and the case list. Cases and case selectors are alphabetical, ignoring capitalization.
6. Configure this study's submission-notification email recipients in **Settings and admins**. There is no global recipient list.
7. Owners can invite other admins by LDAP username from the same settings page, with optional email delivery.

A coder starts with the current shared codebook and current instructions. They can inspect the questions and guidelines in the coding screen, develop their personal codebook, select passages, apply multiple codes, and add/edit annotation memos. Overlapping annotations are supported. Markdown and safe embedded HTML are rendered with source-mapped UTF-16 positions; the Reading view control exposes canonical source text. Hashes and source text are not rewritten to render documents.

Use **Read** to familiarize yourself with assigned corpus items without coding highlights or controls. **Previous**, **Next**, and the searchable **Browse items** dialog navigate documents across cases, including submitted cases. Reading options expose metadata and rendered/source text. **Code** remains the starting mode on every visit. The browser remembers the last document and approximate reading position separately for each coder session, without storing corpus text. Switching modes retains your document and position; unsaved annotations must be saved or discarded before reading. Reading does not mark items reviewed or change coding status.

The coding panel guides passage selection, code choice and saving, with an immediate passage preview. Taxonomy branches can be collapsed; searching reveals matching concepts with their ancestors while preserving collapse choices and selected codes. **View definition** shows the existing evidence memo, references and researcher rationale separately. The case list shows saved annotation counts, status and submitted progress. After submission, **Next case** opens the next unsubmitted case without advancing automatically.

Coders can select **Nothing to code in this document** for the currently selected document. This is stored per coder and assigned document version, requires no saved annotations in that document, and can be cleared before coding it. Other documents in the case remain available for coding. The case-level flag is computed: it is true only when every assigned document is marked Nothing to code, and false for mixed cases or cases without documents. Submissions, JSON/GitHub exports and reports retain the document outcomes and the derived case result. Earlier case-level declarations are inherited by their assigned documents with explicit legacy provenance; historical submissions and saved reports are not rewritten. Older empty submissions are not treated as explicit negative findings.

Submitting locks the case and captures annotations, per-document Nothing to code declarations and the derived case flag, personal codebook, source document versions and instructions used. Coders can unsubmit to edit again. Admins can explicitly update instructions for an existing coder session; previous submissions remain immutable. Updating instructions does not synchronize codebooks automatically.

Study admins review codebook proposals using the session base, submitted personal book and current shared book. Accept, reject or map changes individually, or use **Accept all proposals** before applying decisions. Merges affect only this study and keep original annotation identities and mappings. Referenced concepts must be archived rather than deleted.

## Corpus ZIP and YAML

Corpus ZIP files contain UTF-8 text files and `manifest.yaml`:

```yaml
version: 1
cases:
  - id: project-a
    name: Project A
    metadata: {repository: 'https://example.org/a'}
documents:
  - id: project-a-policy
    name: AI_POLICY.md
    path: texts/policy.md
    cases: [project-a]
    metadata: {source: 'https://example.org/a/AI_POLICY.md'}
```

Imports always target an explicit study. Reusing the same manifest identifiers in another study creates independent data. Importing a changed text creates a new immutable document version; existing assignments keep their pinned versions. The importer enforces a 100 MB uncompressed limit and reads files without extracting them to the filesystem.

Codebooks use YAML schema version 1 with UUID concepts, `kind` (`code` or `category`), `parent`, `name`, `memo`, `references`, `rationale`, `archived` and optional `color` (`#RRGGBB`). Export an existing study or personal codebook to inspect the complete format. Imported provenance metadata is retained. Corpus references must match a document/hash/passage in the target study.

CLI corpus import:

```sh
python manage.py import_corpus corpus.zip --study STUDY_UUID
make web-import STUDY=STUDY_UUID CORPUS=/path/to/corpus.zip
```

The study UUID is visible in the study URL. The application has no global corpus/codebook bootstrap or QualCoder importer. Original research files remain in the separate research repository.

## Reports and retained records

**Reports** provides codebook evidence (source memos, references, rationale, excerpts and counts) and side-by-side document comparisons. The default uses the latest available submission per coder/case; **Current work** explicitly includes drafts. Different document versions are flagged and never aligned by offsets. Matching versions support synchronized scrolling and passage comparisons at selection boundaries. These compare code identities, not statistical agreement.

One annotation is one coded passage per coder session. Multiple codes on a passage do not multiply category totals. Counts distinguish direct coding and descendant rollups, distinct documents, document versions, cases and coder sessions. Original identities and accepted shared mappings are separate views. Identical names alone never merge concepts.

Saved reports capture study identity, the current questions/guidelines, each coder's actual instructions, codebooks, texts/hashes, coding, mappings and filters. Subsequent changes cannot modify them. Exports include standalone HTML (with inline Markdown renderer), excerpts CSV, counts CSV, full-provenance JSON and browser Print/PDF. CSV formula prefixes are escaped; JSON retains source text exactly.

**Delete coder session**, **Remove assignment** and **Delete submitted case** remove active access or review entries while retaining research records in the study's **Archive**. A latest withdrawn submission reopens its case. Removing an older submission does not unlock a newer one. Reassigning a removed case restores its coding and pinned versions. A withdrawal cannot be merged and does not undo previously accepted shared-codebook changes. Existing saved reports never change.

## Deployment and authentication

Docker images run on amd64/arm64 with Python only; the browser bundle is checked in. Configure PostgreSQL, a persistent database volume, HTTPS, Authelia and the trusted proxy headers before starting the deployed app. Administrator paths are `/` and `/admin/*`; private coder paths are `/access/*`, `/work/*` and `/api/*`. Static files and `/healthz/` do not require admin authentication.

Set these through a protected environment file, not Git:

- `DEBUG=0`, `DJANGO_SECRET_KEY`, `PUBLIC_BASE_URL`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`.
- `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.
- `AUTHELIA_AUTH_ENABLED=1`, `AUTHELIA_ADMIN_GROUP=coding-admins`, `AUTHELIA_PROXY_SECRET` (at least 32 characters), `AUTHELIA_TRUSTED_PROXIES` (proxy IP/CIDR list).

The proxy must authenticate admins and supply `Remote-User`, `Remote-Groups`, optional `Remote-Email`, and `X-Coding-Proxy-Secret`. Strip/rewrite incoming identity headers. The app checks the actual connecting proxy address and secret on every admin request. Deployed admin access requires Authelia; Django password cookies cannot bypass it. LDAP identity is normalized to a case-insensitive username. User/email records are refreshed from trusted Authelia headers.

```sh
make web-up
make web-migrate
```

Run migrations before starting the app. The mailer uses the same environment/image and waits for app health. Store TLS/proxy configuration outside the application repository. `deploy/` contains infrastructure templates; keep secrets out of those templates.

This is a pre-production application with a clean study-scoped baseline. Fresh installations run the normal migrations; current installations also apply the nullable admin-session ownership field and uniqueness constraint. There are no data-conversion layers, default studies, old global routes, or compatibility imports. LDAP and source research files are not reset.

## Transactional email

Set `CASE_EMAIL_ENABLED=1`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS=1` or `SMTP_TLS=1`, and `MAIL_FROM`. Credentials and a stable `DJANGO_SECRET_KEY` belong in the protected environment. Choose one TLS mode. Configure submission recipients per study in the application.

Coder invitations and admin invitations are queued by explicit administrator actions. Submission notices include study, coder, case and a study-scoped review link. The durable queue uses leases and retry backoff. SMTP failure does not roll back a submission. Pending private-link email bodies are encrypted and cleared after delivery; replacing/revoking a link cancels old invitations. Withdrawing submissions cancels unsent notices. Admin invitation delivery is canceled when an invitation is accepted or revoked. Worker:

```sh
python manage.py deliver_notifications --watch
```

## Backup and restore

A complete PostgreSQL dump includes studies, membership/invitations, instructions/codebook revisions, source text, coding, saved reports and email queues. Keep SMTP secrets and `DJANGO_SECRET_KEY` separately in protected configuration.

```sh
make web-backup WEB_BACKUP=/secure/path/coding.sql
# Stop app and mailer, restore into an empty dedicated database:
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U coding coding < /secure/path/coding.sql
# Restart app and mailer after restore.
```

## Development and verification

For local development only, use `DEBUG=1`, `AUTHELIA_AUTH_ENABLED=0` and SQLite, or a disposable PostgreSQL database. Password-authenticated local staff accounts are for development/testing; deployed users use Authelia.

```sh
python -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
make web-test PYTHON=.venv/bin/python
```

Backend checks cover study isolation, invitations/ownership, group removal, cross-study identifiers/relationships, protocol snapshots, imports, merges, reports, private-link isolation, Unicode offsets, concurrency and removal. PostgreSQL concurrency tests require a disposable DB user with permission to create test databases. Browser checks:

```sh
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/google-chrome python manage.py test \
  corpus.browser_study_tests corpus.browser_tests corpus.browser_markdown_tests \
  corpus.browser_reporting_tests corpus.browser_removal_tests
```

Markdown renderer sources are in `frontend/`. Rebuild its pinned bundle and third-party notices with Node 22+:

```sh
cd frontend
npm ci
npm test
npm run build
```

### Logout and admin coding

**Log out** ends the application session (including private-link access), then opens a public signed-out page. It does not sign out of Authelia, revoke invitation links, or remove coding. Returning to a protected admin page can immediately authenticate through SSO again. Original coder links remain usable. Authenticated pages and coding APIs use `no-store` responses.

**Code full corpus** in each study is real coding included in reports. Each study admin gets a separate, persistent personal coding session using SSO, without a bearer link. Reopening it resumes existing coding and assigns new cases. Existing assignments keep their pinned document versions. Personal codebooks and instructions start from the current published revisions; later shared edits do not overwrite them. Use the normal submit/unsubmit and proposal review workflow. Admin sessions appear with an “admin” label in management and reports and cannot receive private links.

### Laptop coding layout

The coding workspace puts the document and code panel side by side. **Assigned cases** opens the case/document drawer. Drag the divider to resize the code panel, or focus it and use Left/Right arrows (Home/End select its limits). The preferred width is remembered in this browser. Below 960px, **Document** and **Codes** switch panels while keeping the annotation draft.

**Focus** hides the global header and admin notice; **Exit Focus** stays in the workbar. **Workspace menu** contains questions/guidelines and codebook tools. **Document options** contains metadata and source/rendered text controls. The document-level **Nothing to code** checkbox has expandable help. Layout controls retain passage selection and memo edits; changing documents still uses the existing unsaved-work checks.

### Graphical shared codebook

Open **Codebook** to edit the published hierarchy. Select a node in the graph or keyboard-accessible hierarchy list, edit its properties, and use **Apply to draft**. **Add concept** creates a child of the selected concept; choose “Root concept” to make it a root. **Draw parent connection** lets you drag from parent to child, replacing the child's previous parent. Select an edge and **Delete selected connection** to make its child a root. Node deletion always asks whether to reparent children or remove the subtree; used identities can be archived instead.

Undo/redo and all edits stay in the browser draft until **Save codebook** publishes one revision. **Discard changes** loads the latest shared version. A concurrent publication produces a conflict and retains the draft so it can be reconciled. Graph, YAML upload and proposal merges all require the expected shared revision. Moving nodes, pan/zoom, collapse/expand and automatic layout only change presentation. Unedited codebook and reference metadata is preserved; evidence memos and researcher rationale have separate fields. Leaving with unsaved changes triggers the browser warning.

If saving fails, keep the editing tab open. The error includes the HTTP status when the proxy returns an empty or HTML response. **Download draft (JSON)** backs up the complete codebook, including current concept edits, references and provenance, for import through the codebook upload. Download before reloading; retrying Save retains the revision conflict checks. A sign-in error offers a separate tab for renewing access.

The graph uses locally bundled Cytoscape.js, dagre and edgehandles. Rebuild it with the existing frontend build command; the Docker image needs no Node runtime. Run `corpus.browser_admin_tools_tests` alongside the browser suite above to exercise graph connections, protected identities, conflicts, draft recovery, logout and admin coding end to end.

### Duplicate coding requests and read-only codebooks

In **Coder sessions**, open **Duplicate request for another coder**, enter the new name and email, and select **Duplicate and send invitation**. The new private request copies all current assignments, including submitted cases, with their pinned document versions. Removed assignments are excluded. The new coder gets empty annotations and personal copies of the currently published codebook and instructions. The original coder's link, coding and invitation remain unchanged. Email and request creation succeed together or roll back together.

Coders can use **View codebook** in the workspace to open a read-only graph in a separate tab. It shows their own personal hierarchy, colors, memos, rationale and references, with search, pan/zoom, layout and collapse/expand. It has no publication endpoint or editing controls. Personal proposal editing remains available from **Edit codebook**. Admin coding workspaces have the same read-only personal view, independent of any private coder session open in the browser.

`corpus.browser_invite_view_tests` exercises duplication and the read-only graph with captured email.

### Start a new coding round

The study owner can use **Settings and admins → Start a new coding round…** to create a fresh, independent study with the same cases and corpus. Choose a new title, upload a replacement YAML codebook or start with an empty one, then select **Create new coding round**. This does not reset or overwrite the original study.

Case keys, names, metadata and document-to-case links are copied, together with every immutable document version, exact text, hashes and source metadata. Research questions, guidelines and their relationships are copied with new identities. Imported codebook and taxonomy metadata is retained; validated corpus-reference IDs are remapped to copied versions while preserving their quotes, hashes and source locations. **Download copy provenance** in the new overview records the original study/revisions and identity mappings. The lineage survives deletion of the original study.

By default, active private coder requests are recreated with fresh private links and the same active case assignments, using the latest copied document versions and the new codebook/instructions. Uncheck **Recreate active private coder assignments** to create no coder requests. Annotations, Nothing to code declarations, submissions, reviews, saved reports, admin coding sessions and archived/removed assignments are not copied. No invitations are sent automatically. Share the fresh links from the new overview when ready. Old links continue to open the original study until you explicitly retire those sessions there.

Only the owner initially has access to the new study; invite other study admins and configure notification recipients explicitly. The source GitHub connection and repository remain with the original study. The new round is a local study without inherited GitHub synchronization. Creation is atomic and repeat-safe, and document text is copied one version at a time to bound memory use.

### GitHub-backed studies

**Create a study from GitHub** imports existing repository data or initializes an empty/README-only repository from a corpus ZIP and codebook YAML through a GitHub App, then freezes the corpus. A separate worker automatically publishes submitted coding, status changes and the shared codebook's replayable patch history. **GitHub** in study navigation shows synchronization status, conflicts, pause/resume and retry controls. Existing studies cannot be attached.

See [GitHub setup, repository format and recovery](docs/GITHUB.md) for App registration, secure server configuration, the `codebook/` and `corpus/` layout, offline history verification and the required real-repository activation check. No GitHub credentials are bundled with this application.

### Permanently delete a study

The study owner can open **Settings and admins → Delete study…** and type the exact current study title to confirm. This removes the study and all its local corpus, coding, submissions, codebook/instruction revisions, reports, invitations, email records and GitHub synchronization jobs. Private links stop working; other studies and user accounts are retained. Remote GitHub files and commits remain in the repository. This operation cannot be undone.

Deletion runs atomically and refuses active email/GitHub deliveries or locked coding operations. Wait for the operation to finish and retry; for GitHub, the owner can pause publication first. Invited study admins cannot delete a study. No extra migration is required for deletion.

Study admins can use **Coder sessions → Show private link → Copy link** to retrieve a coder's active invitation URL without replacing it. Private tokens are stored encrypted using a purpose-specific key derived from `DJANGO_SECRET_KEY`; authentication continues to use token hashes. Revealing a link requires authenticated study access and a CSRF-protected POST, and its response is not cached. Revocation, rotation and session deletion invalidate or clear the stored token; no tokens are exported to GitHub. Keep the server secret stable and include it in protected deployment backups.

Previously issued links that have no encrypted token remain valid but cannot be reconstructed from their hashes. The interface explains this and lets the admin explicitly generate a new link; no link is rotated automatically.

## Add new corpus files

In a study, choose **Cases and texts → Upload new files** (also linked from the overview). Upload UTF-8 `.md`, `.markdown`, or `.txt` files individually or in `.zip` archives, select an existing case or name a new one, then review the text previews and optional source URLs/notes before confirming. A batch accepts up to 100 files and 20 MB. Imports preserve exact text, Unicode and line endings, and never replace an existing document. Duplicate file names and `.coding` directory collisions are rejected. Each confirmation is atomic and repeat-safe.

After import, explicitly choose which coders receive the new texts. Existing assignments keep their pinned documents and annotations; selected open assignments gain the additional versions and a new revision so stale browser edits conflict. Submitted cases require explicit reopening before receiving new texts. A new case assignment includes the whole case. Unselected sessions and submitted snapshots remain unchanged.

For GitHub studies, approved uploads append new repository paths, metadata and a `corpus-added` event in the same database transaction. The worker publishes these files with the manifest in one commit. Existing corpus contents remain immutable; external corpus edits still block synchronization. The expected published corpus advances only when its durable snapshot is published. Recovering a lost response does not create another commit, including when later uploads are waiting.

Previews are private to the uploading study admin and expire after one hour. Imported batch receipts remain available under **Your recent uploads** for later assignment. The GitHub worker removes expired previews; without that worker, schedule `python manage.py prune_corpus_uploads`. Source corpus files, existing annotations and submitted snapshots are preserved.

ZIP uploads use the same preview, confirmation and explicit assignment steps. No manifest is required. All documents go to the selected case; subdirectories are flattened and the original archive name, member path and archive SHA-256 are retained in document metadata. File-name and `.coding` directory collisions reject the entire batch. ZIP and loose files may be combined, within 100 documents and 20 MB total uploaded **and uncompressed** content. Only standard stored/deflated ZIPs containing supported text files are accepted; nested ZIPs and other file types are rejected. macOS service files (`__MACOSX`, `.DS_Store`, `._*`) are ignored. Path traversal, absolute/Windows paths, links, special files, encryption, malformed archives and CRC errors are rejected before any corpus changes. Archives are read in memory and never extracted to the server filesystem. This preserves existing documents, annotations, submissions and personal codebooks.

## Import a batch of new cases

Use **Upload new files → Import multiple cases from ZIP → Preview cases**. This mode requires no existing case selection or manually supplied case name. It accepts up to 500 cases, 2,000 case documents and 100 MB uploaded/uncompressed content. It supports:

- One top-level directory per case (an optional `corpus/` wrapper is accepted). Nested document paths remain human-readable document titles. Example: `Project A/README.md`, `Project B/docs/policy.md`.
- A root `manifest.yaml` with `version: 1`, `cases: [{id, name, metadata}]`, and `documents: [{id, name, path, cases: [case-id], metadata}]`, with each document assigned to one declared case. Paths, identity uniqueness, content hashes when supplied, UTF-8 and metadata are validated. Unlisted documents or missing members are rejected. Case metadata, document metadata and provenance are preserved; original identities are retained in metadata. Stored repository filenames are deterministic hashes, so nested titles and repeated basenames across cases remain unambiguous.

The preview lists all inferred cases and their documents. Confirmation creates the whole batch atomically, or nothing on any error; existing case names/imported identities are rejected, never silently merged. Published codebooks, existing documents, annotations, pinned assignments and submitted snapshots remain unchanged. GitHub export is queued once for the whole batch. No source ZIP or research export is modified.

After import, explicitly assign all new cases to selected coders, or use **Assign this case** for individual choices. Confirmation and assignment are repeat-safe. Existing single-case previews and imported receipts continue to work. The model-state migration enables lossless packed storage for large internal upload/synchronization snapshots. Existing JSON records remain readable; published corpus contents, annotations, codebooks and offsets are not converted or changed. Deploy the web and worker images together because they share these internal snapshots.

Large internal upload arrays and GitHub snapshot maps are compressed before JSONB storage to prevent PostgreSQL parse-memory spikes. The API, YAML/CSV exports and domain objects still expose the original complete data. Batch metadata used for queries remains plain JSON. Decompression is bounded and validated; ordinary existing JSON rows are read unchanged. PostgreSQL migration 0007 records the field behaviour without rewriting existing corpus data. Validate large archives against a **separate PostgreSQL instance**, with an explicit memory limit; a separate database on the production instance does not provide resource isolation.
