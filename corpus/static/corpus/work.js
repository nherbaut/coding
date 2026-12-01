"use strict";
const $ = (selector) => document.querySelector(selector);
const csrf = $("[name=csrfmiddlewaretoken]").value;
let chosenCodes = new Set();
const documentViews = new Map();
const collapsedCodes = new Set();
const readingSectionFolds = new Map();
let readingMode = false;
let restoringPosition = false;
let positionTimer;
let positionGeneration = 0;
const readingStorageKey = `corpus-reading:${$("#workspace-config").dataset.session}`;
let readingHistory;
try {
  const saved = JSON.parse(localStorage.getItem(readingStorageKey));
  readingHistory = saved && typeof saved === "object" && !Array.isArray(saved) &&
    saved.positions && typeof saved.positions === "object" && !Array.isArray(saved.positions)
    ? saved : { positions: {} };
} catch {
  readingHistory = { positions: {} };
}
let state,
  assignment,
  documentVersion,
  selected = null,
  editing = null,
  editingCode = null,
  busy = false;
const status = (message, error = false) => {
  $("#save-status").textContent = message;
  $("#save-status").classList.toggle("error", error);
};
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
async function api(path, body) {
  const response = await fetch(
    path.replace(/^\/api\//, $("#workspace-config").dataset.apiBase),
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
          body: JSON.stringify(body),
        },
  );
  let data;
  try {
    data = await response.json();
  } catch {
    throw Error("Request failed. Reload your private link if access expired.");
  }
  if (!response.ok) throw Error(data.error || "Access denied");
  return data;
}
async function reload() {
  if (state) rememberReadingPosition();
  const previous = assignment?.id ?? readingHistory.last?.assignment,
    doc = documentVersion?.id ?? readingHistory.last?.document;
  state = await api("/api/state/");
  const allowedPositions = new Set(state.assignments.flatMap((owner) =>
    owner.documents.map((doc) => `${owner.id}:${doc.id}`)));
  readingHistory.positions = Object.fromEntries(Object.entries(readingHistory.positions)
    .filter(([key]) => allowedPositions.has(key)));
  assignment =
    state.assignments.find((a) => a.id === previous) || state.assignments[0];
  documentVersion =
    assignment?.documents.find((d) => d.id === doc) || assignment?.documents[0];
  render();
}
async function openDocument(nextAssignment, nextDocument) {
  if (busy) return;
  if (
    !editing &&
    hasUnsavedAnnotation() &&
    !confirm("Discard this unsaved annotation?")
  )
    return;
  clearTimeout(autosaveTimer);
  if (editing && selected) {
    const saved = await saveAnnotation(
      {
        ...selected,
        id: editing,
        codes: [...chosenCodes],
        memo: $("#memo").value,
      },
      true,
    );
    if (!saved) return;
  }
  rememberReadingPosition();
  assignment = nextAssignment;
  documentVersion = nextDocument;
  selected = null;
  editing = null;
  chosenCodes.clear();
  $("#memo").value = "";
  render();
}
function render() {
  clearTimeout(positionTimer);
  restoringPosition = true;
  closeAnnotationMenu();
  document.body.classList.toggle("reading-mode", readingMode);
  $("#read-mode").setAttribute("aria-pressed", String(readingMode));
  $("#code-mode").setAttribute("aria-pressed", String(!readingMode));
  $("#read-mode").classList.toggle("secondary", !readingMode);
  $("#code-mode").classList.toggle("secondary", readingMode);
  $("#read-mode").disabled = busy;
  $("#code-mode").disabled = busy;
  $("#reading-navigation").hidden = !readingMode;
  $("#reading-item-title").textContent = documentVersion?.name || "No document";
  const items = readingItems();
  const itemIndex = items.findIndex((item) => item.assignment === assignment &&
    item.document.id === documentVersion?.id);
  $("#previous-item").disabled = busy || itemIndex <= 0;
  $("#next-item").disabled = busy || !items.length || itemIndex === items.length - 1;
  $("#browse-items").disabled = busy || !state.assignments.length;
  $("#reading-position").textContent = itemIndex >= 0
    ? `${itemIndex + 1} of ${items.length}` : `0 of ${items.length}`;
  $("#empty-document").hidden = !documentVersion || !!documentVersion.text;
  $("#files").replaceChildren();
  for (const a of state.assignments) {
    const heading = element("h3");
    const caseButton = element("button", undefined, "case-button");
    if (a.id === assignment?.id) caseButton.classList.add("active");
    caseButton.append(element("span", a.case, "case-name"));
    const badges = element("span", undefined, "case-badges");
    badges.append(element("span", a.locked ? "Submitted" : "In progress", "case-status"));
    const negativeCount = a.documents.filter((d) => d.no_findings).length;
    if (a.no_findings) badges.append(element("span", "Nothing to code (all documents)", "case-status"));
    else if (negativeCount) badges.append(element("span",
      `${negativeCount} document${negativeCount === 1 ? "" : "s"}: Nothing to code`, "case-status"));
    caseButton.append(badges, element("small",
      `${a.annotations.length} saved annotation${a.annotations.length === 1 ? "" : "s"}`));
    caseButton.onclick = () => openDocument(a, a.documents[0]);
    heading.append(caseButton);
    $("#files").append(heading);
    for (const d of a.documents) {
      const b = element(
        "button",
        d.name + (d.no_findings ? " · Nothing to code" : ""),
        d.id === documentVersion?.id && a.id === assignment?.id ? "active" : "",
      );
      b.onclick = () => openDocument(a, d);
      $("#files").append(b);
    }
  }
  const submittedCount = state.assignments.filter((a) => a.locked).length;
  $("#case-progress").textContent = `${submittedCount} / ${state.assignments.length} cases submitted`;
  $("#next-case").hidden = !assignment?.locked || !nextUnsubmittedCase();
  $("#next-case").disabled = busy;
  $("#completion-status").textContent = state.assignments.length &&
    submittedCount === state.assignments.length ? "All cases submitted" : "";
  $("#analysis-outcome").hidden = !documentVersion;
  $("#no-findings").checked = !!documentVersion?.no_findings;
  $("#no-findings").disabled = !documentVersion || assignment.locked || busy ||
    assignment.annotations.some((a) => a.document === documentVersion.id) || hasUnsavedAnnotation();
  $("#no-findings").setAttribute("aria-describedby", "no-findings-help");
  $("#no-findings-help").textContent = assignment?.annotations.some((a) => a.document === documentVersion?.id)
    ? "This document has saved annotations. Nothing to code is available only for an empty document analysis."
    : "I reviewed this document and found no relevant passages to code. This choice applies only to this document; submit the case when all documents are finished.";
  $("#case-title").textContent = assignment?.case || "No cases assigned";
  $("#document-title").textContent =
    documentVersion?.name ||
    (assignment
      ? "This case has no text documents."
      : "Your admin can assign cases to this session.");
  $("#metadata").textContent = JSON.stringify(
    documentVersion?.metadata || {},
    null,
    2,
  );
  $("#submit-case").hidden = !!assignment?.locked;
  $("#submit-case").disabled = !assignment || assignment.locked || busy;
  $("#unsubmit-case").hidden = !assignment?.locked;
  $("#unsubmit-case").disabled = busy;
  $("#save-annotation").disabled = !assignment || assignment.locked || busy;
  $("#memo").disabled = !!assignment?.locked;
  $("#selection").textContent = selected?.selected_text || "";
  $("#cancel-edit").hidden = !editing;
  renderText();
  renderCodes();
  renderAnnotations();
  renderDraftStatus();
  restoreReadingPosition();
}
function applyCodeColors(node, ids) {
  const colors = [
    ...new Set(
      ids
        .sort()
        .map((id) => state.colors[id])
        .filter(Boolean),
    ),
  ];
  if (!colors.length) return;
  const stops = colors.flatMap((color, index) => {
    const tint = `color-mix(in srgb, ${color} 40%, white)`;
    return [
      `${tint} ${(index * 100) / colors.length}%`,
      `${tint} ${((index + 1) * 100) / colors.length}%`,
    ];
  });
  node.style.background = `linear-gradient(to bottom, ${stops.join(",")})`;
  node.style.color = "#24332e";
}
function hasUnsavedAnnotation() {
  if (!selected) return false;
  if (!editing) return true;
  const saved = assignment.annotations.find((item) => item.id === editing);
  return (
    !saved ||
    saved.memo !== $("#memo").value ||
    JSON.stringify([...saved.codes].sort()) !==
      JSON.stringify([...chosenCodes].sort())
  );
}
function renderDraftStatus() {
  const count =
    assignment?.annotations.filter(
      (item) => item.document === documentVersion?.id,
    ).length || 0;
  $("#annotation-count").textContent =
    `${count} saved annotation${count === 1 ? "" : "s"}`;
  const pending = hasUnsavedAnnotation();
  $("#no-findings").disabled = !documentVersion || assignment.locked || busy ||
    assignment.annotations.some((a) => a.document === documentVersion.id) || pending;
  $("#annotation-guidance").textContent = assignment?.locked
    ? "Submitted case. Use Unsubmit case to reopen it for changes."
    : pending
      ? chosenCodes.size
        ? "Unsaved annotation. Click Save annotation to keep this highlight."
        : "Choose a code, then click Save annotation."
      : documentVersion?.no_findings
        ? "Nothing to code saved for this document. Submit the case when all documents are finished."
        : editing ? "Annotation saved. Changes to this annotation save automatically."
          : assignment ? "Select a passage to start a new annotation." : "";
  const canCode = assignment && !assignment.locked && !documentVersion?.no_findings && documentVersion;
  $("#coding-steps").hidden = !canCode;
  const currentStep = !selected ? 0 : !chosenCodes.size ? 1 : 2;
  [...$("#coding-steps").children].forEach((step, index) => {
    if (canCode && index === currentStep) step.setAttribute("aria-current", "step");
    else step.removeAttribute("aria-current");
  });
  $("#selection").hidden = !selected;
  $("#selection").textContent =
    selected
      ? CorpusMarkdown.visibleText(
          $("#document"),
          selected.start,
          selected.end,
        ) || selected.selected_text
      : "";
  $("#annotation-guidance").hidden = !$("#annotation-guidance").textContent;
  $("#save-annotation").disabled =
    !selected || !chosenCodes.size || !!assignment?.locked || !!documentVersion?.no_findings || busy;
  $("#cancel-edit").hidden = !selected;
  $("#cancel-edit").textContent = editing ? "Cancel edit" : "Clear selection";
}
function renderText() {
  const root = $("#document");
  root.replaceChildren();
  $("#section-folding-controls").hidden = true;
  if (!documentVersion) return;
  const text = documentVersion.text;
  let annotations = readingMode ? [] : assignment.annotations.filter(
    (a) => a.document === documentVersion.id,
  );
  if (!readingMode && selected?.document === documentVersion.id && hasUnsavedAnnotation()) {
    annotations = annotations.filter((item) => item.id !== editing);
    annotations.push({ ...selected, codes: [...chosenCodes], preview: true });
  }
  const position = readingHistory.positions[readingPositionKey()];
  const storedView = position?.hash === documentVersion.hash && typeof position.formatted === "boolean"
    ? position.formatted : undefined;
  const formatted =
    documentViews.get(documentVersion.id) ?? storedView ??
    CorpusMarkdown.isMarkdown(
      documentVersion.name,
      documentVersion.metadata,
      documentVersion.text,
    );
  $("#document-view").value = formatted ? "rendered" : "source";
  CorpusMarkdown.render(
    root,
    text,
    annotations,
    (textNode, active) => {
      const mark = element("mark");
      mark.append(textNode);
      if (active.some((item) => item.preview && !item.codes.length)) {
        mark.classList.add("annotation-selection");
      } else {
        applyCodeColors(
          mark,
          active.flatMap((item) => item.codes),
        );
      }
      if (active.some((item) => item.preview))
        mark.classList.add("annotation-preview");
      mark.title = active
        .flatMap((a) =>
          a.codes.map(
            (id) => state.codebook.codes.find((c) => c.id === id)?.name || id,
          ),
        )
        .join(", ");
      const saved = active.filter((item) => !item.preview);
      if (saved.length && !active.some((item) => item.preview)) {
        mark.classList.add("annotation-highlight");
        mark.tabIndex = 0;
        mark.setAttribute("role", "button");
        mark.setAttribute("aria-label", `Edit annotation memo: ${mark.title}`);
        mark.title +=
          " — Click to view or edit memos; right-click for annotation actions";
        mark.onclick = () => openAnnotationMemos(saved);
        mark.oncontextmenu = (event) => {
          event.preventDefault();
          openAnnotationMenu(saved, event.clientX, event.clientY, mark);
        };
        mark.onkeydown = (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            openAnnotationMemos(saved);
          } else if (
            event.key === "ContextMenu" ||
            (event.shiftKey && event.key === "F10")
          ) {
            event.preventDefault();
            const rect = mark.getBoundingClientRect();
            openAnnotationMenu(saved, rect.left, rect.bottom, mark);
          }
        };
      }
      return mark;
    },
    formatted,
  );
  $("#section-folding-controls").hidden = true;
  if (readingMode && formatted) foldReadingSections(root);
}
function collapsedReadingSections() {
  const key = `${readingPositionKey()}:${documentVersion.hash}`;
  if (!readingSectionFolds.has(key)) {
    const saved = readingHistory.positions[readingPositionKey()];
    const indexes = saved?.hash === documentVersion.hash && Array.isArray(saved.collapsedSections)
      ? saved.collapsedSections.filter((i) => Number.isInteger(i) && i >= 0) : [];
    readingSectionFolds.set(key, new Set(indexes));
  }
  return readingSectionFolds.get(key);
}
function setReadingSection(section, collapsed) {
  const toggle = section.querySelector(":scope > .reading-section-heading > button");
  const content = section.querySelector(":scope > .reading-section-content");
  const index = Number(section.dataset.sectionIndex);
  toggle.setAttribute("aria-expanded", String(!collapsed));
  toggle.setAttribute("aria-label", `${collapsed ? "Expand" : "Collapse"} section: ${toggle.dataset.heading}`);
  toggle.textContent = collapsed ? "▸" : "▾";
  content.hidden = collapsed;
  if (collapsed) collapsedReadingSections().add(index);
  else collapsedReadingSections().delete(index);
}
function foldReadingSections(root) {
  const nodes = [...root.childNodes];
  const stack = [];
  let index = 0;
  const collapsed = collapsedReadingSections();
  for (const node of nodes) {
    if (/^H[1-6]$/.test(node.nodeName)) {
      const level = Number(node.nodeName[1]);
      while (stack.length && stack.at(-1).level >= level) stack.pop();
      const section = element("section", undefined, "reading-section");
      section.dataset.sectionIndex = index;
      const heading = element("div", undefined, "reading-section-heading");
      const toggle = element("button", undefined, "reading-section-toggle secondary");
      toggle.type = "button";
      toggle.dataset.heading = node.textContent;
      const content = element("div", undefined, "reading-section-content");
      content.id = `reading-section-${documentVersion.id}-${index}`;
      toggle.setAttribute("aria-controls", content.id);
      heading.append(toggle, node);
      section.append(heading, content);
      (stack.at(-1)?.content || root).append(section);
      setReadingSection(section, collapsed.has(index));
      toggle.onclick = () => {
        setReadingSection(section, !content.hidden);
        rememberReadingPosition();
      };
      stack.push({level, content});
      index++;
    } else (stack.at(-1)?.content || root).append(node);
  }
  $("#section-folding-controls").hidden = !index;
}
for (const [id, collapsed] of [["expand-sections", false], ["collapse-sections", true]]) {
  $(`#${id}`).onclick = () => {
    if (!readingMode || !documentVersion) return;
    for (const section of $("#document").querySelectorAll(".reading-section"))
      setReadingSection(section, collapsed);
    rememberReadingPosition();
  };
}
const termOrder = new Intl.Collator("en", {
  sensitivity: "base",
  numeric: true,
});
function hierarchyEntries(codes, excludedId = null) {
  const entries = [];
  function visit(parent, depth, ancestors) {
    const children = codes
      .filter((code) => (code.parent || null) === parent)
      .sort(
        (a, b) => termOrder.compare(a.name, b.name) || a.id.localeCompare(b.id),
      );
    for (const code of children) {
      if (code.id === excludedId) continue;
      const path = [...ancestors, code.name];
      entries.push({ code, depth, path: path.join(" › ") });
      visit(code.id, depth + 1, path);
    }
  }
  visit(null, 0, []);
  return entries;
}
function bounceSaveButton() {
  const button = $("#save-annotation");
  for (const animation of button.getAnimations()) animation.cancel();
  if (
    button.disabled ||
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  )
    return;
  button.animate(
    [
      { transform: "translateY(0)" },
      { transform: "translateY(-6px)" },
      { transform: "translateY(0)" },
      { transform: "translateY(-2px)" },
      { transform: "translateY(0)" },
    ],
    { duration: 380, easing: "ease-out" },
  );
}
function renderCodes() {
  const root = $("#code-tree");
  const chosen = chosenCodes;
  root.replaceChildren();
  const search = $("#code-search").value.trim().toLowerCase();
  const entries = hierarchyEntries(state.codebook.codes);
  const visible = entries.filter(({code}) => !code.archived || (editing && chosen.has(code.id)));
  const byId = new Map(entries.map(({code}) => [code.id, code]));
  const matched = new Set();
  for (const {code} of visible) {
    if (search && code.name.toLowerCase().includes(search)) {
      let term = code;
      while (term) {
        matched.add(term.id);
        term = byId.get(term.parent);
      }
    }
  }
  for (const { code, depth, path } of visible) {
    let ancestor = byId.get(code.parent);
    let collapsed = false;
    while (ancestor) {
      if (collapsedCodes.has(ancestor.id)) collapsed = true;
      ancestor = byId.get(ancestor.parent);
    }
    if (search ? !matched.has(code.id) : collapsed) continue;
    const row = element("div", undefined, "code-row");
    row.dataset.codeId = code.id;
    row.style.paddingLeft = Math.min(depth, 6) * 12 + "px";
    const hasChildren = visible.some(({code: child}) => child.parent === code.id);
    if (hasChildren) {
      const toggle = element("button", !search && collapsedCodes.has(code.id) ? "▸" : "▾", "code-toggle secondary");
      toggle.type = "button";
      toggle.setAttribute("aria-label", `Toggle ${code.name}`);
      toggle.setAttribute("aria-expanded", String(!!search || !collapsedCodes.has(code.id)));
      toggle.disabled = !!search;
      toggle.onclick = () => {
        if (collapsedCodes.has(code.id)) collapsedCodes.delete(code.id);
        else collapsedCodes.add(code.id);
        renderCodes();
        root.querySelector(`[data-code-id="${code.id}"] .code-toggle`)?.focus();
      };
      row.append(toggle);
    }
    const label = element("label");
    if (code.kind === "code") {
      const input = element("input");
      input.type = "checkbox";
      input.value = code.id;
      input.checked = chosen.has(code.id);
      input.disabled = !selected || !!assignment?.locked || !!code.archived;
      input.onchange = () => {
        if (input.checked) chosenCodes.add(code.id);
        else chosenCodes.delete(code.id);
        renderText();
        renderDraftStatus();
        if (input.checked) bounceSaveButton();
      };
      label.append(input);
      const swatch = element("span", undefined, "code-swatch");
      swatch.style.backgroundColor = state.colors[code.id];
      swatch.setAttribute("aria-hidden", "true");
      label.append(swatch);
    }
    label.append(document.createTextNode(code.name));
    label.title = code.memo;
    row.append(label);
    const definition = element("button", "ⓘ", "secondary definition-button");
    definition.type = "button";
    definition.setAttribute("aria-label", "View definition of " + code.name);
    definition.onclick = () => showDefinition(code, path);
    row.append(definition);
    const edit = element("button", "⋯", "secondary");
    edit.setAttribute("aria-label", "Edit " + code.name);
    edit.onclick = () => openCode(code);
    row.append(edit);
    root.append(row);
  }
}

function referenceDetails(value) {
  if (Array.isArray(value)) {
    const list = element("ul");
    for (const item of value) {
      const entry = element("li");
      entry.append(referenceDetails(item));
      list.append(entry);
    }
    return list;
  }
  if (value && typeof value === "object") {
    const details = element("dl", undefined, "definition-reference");
    for (const [key, content] of Object.entries(value)) {
      const field = element("dd");
      field.append(referenceDetails(content));
      details.append(element("dt", key.replaceAll("_", " ")), field);
    }
    return details;
  }
  return element("span", String(value ?? ""), "definition-text");
}
function showDefinition(code, path) {
  $("#definition-title").textContent = code.name;
  $("#definition-path").textContent = path;
  const root = $("#definition-content");
  root.replaceChildren();
  root.append(element("h3", "Memo · quoted evidence and citation"),
    element("p", code.memo || "No memo provided.", "definition-text"));
  if (code.references?.length) {
    root.append(element("h3", "References"));
    for (const reference of code.references)
      root.append(referenceDetails(reference));
  }
  if (code.rationale) root.append(element("h3", "Researcher rationale"),
    element("p", code.rationale, "definition-text"));
  $("#definition-dialog").showModal();
}
function nextUnsubmittedCase() {
  if (!assignment) return null;
  const index = state.assignments.indexOf(assignment);
  for (let offset = 1; offset < state.assignments.length; offset++) {
    const next = state.assignments[(index + offset) % state.assignments.length];
    if (!next.locked) return next;
  }
  return null;
}
$("#next-case").onclick = () => {
  const next = nextUnsubmittedCase();
  if (next) openDocument(next, next.documents[0]);
};
function renderAnnotations() {
  const root = $("#annotations");
  root.replaceChildren();
  for (const a of assignment?.annotations.filter(
    (a) => a.document === documentVersion?.id,
  ) || []) {
    const card = element("article", undefined, "annotation");
    const quote = element(
      "blockquote",
      CorpusMarkdown.visibleText($("#document"), a.start, a.end) ||
        a.selected_text,
    );
    applyCodeColors(quote, a.codes);
    card.append(quote);
    for (const id of a.codes) {
      const tag = element(
        "span",
        state.codebook.codes.find((c) => c.id === id)?.name || id,
        "tag",
      );
      applyCodeColors(tag, [id]);
      card.append(tag);
    }
    if (a.memo) card.append(element("p", a.memo));
    if (!assignment.locked) {
      const memoButton = element("button", "Edit memo", "secondary");
      memoButton.onclick = () => openAnnotationMemos([a]);
      card.append(memoButton);
      const edit = element("button", "Edit", "secondary");
      edit.onclick = () => {
        editing = a.id;
        selected = { ...a };
        chosenCodes = new Set(a.codes);
        $("#memo").value = a.memo;
        render();
      };
      const remove = element("button", "Delete", "secondary");
      remove.onclick = () => deleteSavedAnnotation(a);
      card.append(edit, remove);
    }
    root.append(card);
  }
}
let annotationMenuAnchor = null;
function closeAnnotationMenu(restoreFocus = false) {
  $("#annotation-context-menu").hidden = true;
  if (restoreFocus && annotationMenuAnchor?.isConnected)
    annotationMenuAnchor.focus();
  annotationMenuAnchor = null;
}
function deleteSavedAnnotation(annotation) {
  if (busy) return;
  if (assignment.locked) {
    status(
      "The admin must reopen this case before annotations can be deleted.",
      true,
    );
    return;
  }
  if (hasUnsavedAnnotation()) {
    status(
      "Save or clear the current annotation before deleting another annotation.",
      true,
    );
    return;
  }
  return saveAnnotation({ id: annotation.id, delete: true });
}
function openAnnotationMenu(annotations, x, y, anchor) {
  closeAnnotationMenu();
  if (busy || hasUnsavedAnnotation()) {
    status(
      "Save or clear the current annotation before opening annotation actions.",
      true,
    );
    return;
  }
  const menu = $("#annotation-context-menu");
  menu.replaceChildren();
  annotationMenuAnchor = anchor;
  for (const annotation of annotations) {
    const group = element("div", undefined, "annotation-menu-group");
    group.dataset.annotationId = annotation.id;
    const names = annotation.codes
      .map(
        (id) => state.codebook.codes.find((code) => code.id === id)?.name || id,
      )
      .join(", ");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", names);
    if (annotations.length > 1) {
      group.append(element("strong", names));
      group.append(element("small", annotation.selected_text.slice(0, 80)));
    }
    const editMemo = element("button", "Edit memo");
    editMemo.type = "button";
    editMemo.setAttribute("role", "menuitem");
    editMemo.disabled = assignment.locked;
    editMemo.onclick = () => {
      closeAnnotationMenu();
      openAnnotationMemos([annotation]);
    };
    const remove = element("button", "Delete annotation");
    remove.type = "button";
    remove.setAttribute("role", "menuitem");
    remove.className = "delete-annotation";
    remove.disabled = assignment.locked;
    remove.onclick = () => {
      closeAnnotationMenu();
      deleteSavedAnnotation(annotation);
    };
    group.append(editMemo, remove);
    menu.append(group);
  }
  menu.hidden = false;
  menu.style.left = `${Math.max(8, Math.min(x, window.innerWidth - menu.offsetWidth - 8))}px`;
  menu.style.top = `${Math.max(8, Math.min(y, window.innerHeight - menu.offsetHeight - 8))}px`;
  menu.querySelector("button:not(:disabled)")?.focus();
}
document.addEventListener("pointerdown", (event) => {
  if (!$("#annotation-context-menu").contains(event.target))
    closeAnnotationMenu();
});
document.addEventListener("keydown", (event) => {
  const menu = $("#annotation-context-menu");
  if (menu.hidden) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeAnnotationMenu(true);
    return;
  }
  if (event.key === "Tab") {
    closeAnnotationMenu();
    return;
  }
  const items = [...menu.querySelectorAll("button:not(:disabled)")];
  if (!items.length) return;
  const current = items.indexOf(document.activeElement);
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    items[
      (current +
        (event.key === "ArrowDown" ? 1 : items.length - 1) +
        items.length) %
        items.length
    ].focus();
  } else if (event.key === "Home" || event.key === "End") {
    event.preventDefault();
    items[event.key === "Home" ? 0 : items.length - 1].focus();
  }
});
window.addEventListener("resize", () => closeAnnotationMenu());
document.addEventListener(
  "scroll",
  (event) => {
    if (!$("#annotation-context-menu").contains(event.target))
      closeAnnotationMenu();
  },
  true,
);
function openAnnotationMemos(annotations) {
  if (busy) {
    status("Wait for the current save to finish.", true);
    return;
  }
  if (hasUnsavedAnnotation()) {
    status("Save or clear the current annotation before editing a memo.", true);
    return;
  }
  const owner = assignment;
  const root = $("#memo-editors");
  root.replaceChildren();
  for (const annotation of annotations) {
    const card = element("article", undefined, "memo-editor");
    card.dataset.annotationId = annotation.id;
    const names = annotation.codes.map(
      (id) => state.codebook.codes.find((code) => code.id === id)?.name || id,
    );
    card.append(element("h3", names.join(", ")));
    const quote = element("blockquote", annotation.selected_text);
    applyCodeColors(quote, annotation.codes);
    card.append(quote);
    const label = element("label", "Memo");
    const input = element("textarea");
    input.rows = 5;
    input.value = annotation.memo;
    input.dataset.savedValue = annotation.memo;
    input.readOnly = owner.locked;
    label.append(input);
    card.append(label);
    const feedback = element(
      "p",
      owner.locked ? "Submitted case. Use Unsubmit case to edit memos." : "",
      "memo-save-status",
    );
    feedback.setAttribute("role", "status");
    const save = element("button", "Save memo");
    save.type = "button";
    save.disabled = owner.locked;
    save.onclick = async () => {
      if (busy) return;
      busy = true;
      const memo = input.value;
      input.readOnly = true;
      for (const button of root.querySelectorAll("button"))
        button.disabled = true;
      feedback.textContent = "Saving…";
      feedback.classList.remove("error");
      try {
        const result = await api(`/api/assignments/${owner.id}/annotations/`, {
          ...annotation,
          revision: owner.revision,
          codebook_revision: state.revision,
          memo,
        });
        owner.revision = result.revision;
        owner.annotations = result.annotations;
        if (editing === annotation.id) {
          selected = {
            ...owner.annotations.find((item) => item.id === annotation.id),
          };
          $("#memo").value = memo;
        }
        input.dataset.savedValue = memo;
        feedback.textContent = "Memo saved";
        status("Memo saved");
      } catch (error) {
        feedback.textContent = error.message;
        feedback.classList.add("error");
      } finally {
        busy = false;
        input.readOnly = owner.locked;
        for (const button of root.querySelectorAll("button"))
          button.disabled = owner.locked;
        render();
      }
    };
    const remove = element(
      "button",
      "Delete annotation",
      "secondary delete-annotation",
    );
    remove.type = "button";
    remove.disabled = owner.locked;
    remove.onclick = async () => {
      if (busy) return;
      for (const button of root.querySelectorAll("button"))
        button.disabled = true;
      feedback.textContent = "Deleting…";
      feedback.classList.remove("error");
      try {
        const deleted = await deleteSavedAnnotation(annotation);
        if (deleted) {
          card.remove();
          status("Annotation deleted");
          if (!root.querySelector(".memo-editor")) $("#memo-dialog").close();
        } else {
          feedback.textContent = $("#save-status").textContent;
          feedback.classList.add("error");
        }
      } finally {
        for (const button of root.querySelectorAll("button"))
          button.disabled = owner.locked;
      }
    };
    const actions = element("div", undefined, "memo-actions");
    actions.append(save, remove);
    card.append(actions, feedback);
    root.append(card);
  }
  $("#memo-dialog").showModal();
}
function captureSelection(event) {
  if (event.type === "mouseup" && event.button !== 0) return;
  if (readingMode || !documentVersion || assignment?.locked || documentVersion?.no_findings || busy) return;
  const selection = window.getSelection();
  if (!selection.rangeCount || selection.isCollapsed) return;
  const range = selection.getRangeAt(0),
    root = $("#document");
  if (
    !root.contains(range.startContainer) ||
    !root.contains(range.endContainer)
  )
    return;
  const backward =
    selection.anchorNode === range.endContainer &&
    selection.anchorOffset === range.endOffset;
  const offsets = CorpusMarkdown.selectionOffsets(root, range);
  if (!offsets) return;
  const { start, end } = offsets;
  selected = {
    document: documentVersion.id,
    document_hash: documentVersion.hash,
    start,
    end,
    selected_text: documentVersion.text.slice(start, end),
  };
  editing = null;
  chosenCodes.clear();
  $("#memo").value = "";
  renderCodes();
  renderText();
  CorpusMarkdown.restoreSelection(root, start, end, backward);
  renderDraftStatus();
}
$("#document-view").onchange = () => {
  if (!documentVersion) return;
  rememberReadingPosition();
  documentViews.set(
    documentVersion.id,
    $("#document-view").value === "rendered",
  );
  renderText();
  renderAnnotations();
  renderDraftStatus();
  restoreReadingPosition();
};
$("#document").addEventListener("mouseup", captureSelection);
$("#document").addEventListener("keyup", captureSelection);
async function saveAnnotation(extra, preserveEditor = false) {
  if (busy) return;
  const targetAssignment = assignment;
  busy = true;
  status("Saving…");
  try {
    const result = await api(
      `/api/assignments/${targetAssignment.id}/annotations/`,
      {
        revision: targetAssignment.revision,
        codebook_revision: state.revision,
        ...extra,
      },
    );
    targetAssignment.revision = result.revision;
    targetAssignment.annotations = result.annotations;
    if (!preserveEditor && assignment === targetAssignment) {
      selected = null;
      editing = null;
      chosenCodes.clear();
      $("#memo").value = "";
    }
    status("All changes saved");
    return true;
  } catch (e) {
    status(e.message, true);
    return false;
  } finally {
    busy = false;
    render();
  }
}
$("#save-annotation").onclick = () => {
  if (!selected) {
    status("Select a passage first", true);
    return;
  }
  saveAnnotation({
    ...selected,
    id: editing,
    codes: [...chosenCodes],
    memo: $("#memo").value,
  });
};
$("#cancel-edit").onclick = () => {
  editing = null;
  selected = null;
  chosenCodes.clear();
  $("#memo").value = "";
  render();
};
$("#code-search").oninput = renderCodes;
$("#no-findings").onchange = async () => {
  const owner = assignment;
  const targetDocument = documentVersion;
  const value = $("#no-findings").checked;
  if (busy || !owner || !targetDocument || owner.locked || hasUnsavedAnnotation()) {
    render();
    return;
  }
  busy = true;
  render();
  $("#no-findings").checked = value;
  status("Saving…");
  try {
    const result = await api(`/api/assignments/${owner.id}/no-findings/`, {
      revision: owner.revision,
      document: targetDocument.id,
      no_findings: value,
    });
    owner.revision = result.revision;
    targetDocument.no_findings = result.no_findings;
    owner.document_outcomes = result.document_outcomes;
    owner.no_findings = result.case_no_findings;
    status(value ? "Nothing to code saved" : "Analysis reopened for coding");
  } catch (error) {
    status(error.message, true);
  } finally {
    busy = false;
    render();
  }
};
$("#unsubmit-case").onclick = async () => {
  if (
    busy ||
    !assignment?.locked ||
    !confirm(
      "Unsubmit this case and reopen it for editing? The previous submission remains in the coding archive.",
    )
  )
    return;
  busy = true;
  try {
    await api(`/api/assignments/${assignment.id}/unsubmit/`, {
      revision: assignment.revision,
    });
    selected = null;
    editing = null;
    chosenCodes.clear();
    $("#memo").value = "";
    await reload();
    status("Case reopened for editing");
  } catch (error) {
    status(error.message, true);
  } finally {
    busy = false;
    render();
  }
};
$("#submit-case").onclick = async () => {
  if (hasUnsavedAnnotation()) {
    status(
      "Save or clear the current annotation before submitting the case.",
      true,
    );
    return;
  }
  if (busy || !confirm("Submit and lock this case for admin review?")) return;
  busy = true;
  try {
    await api(`/api/assignments/${assignment.id}/submit/`, {
      revision: assignment.revision,
    });
    status("Case submitted");
    await reload();
  } catch (e) {
    status(e.message, true);
  } finally {
    busy = false;
    render();
  }
};
$("#open-instructions").onclick = () => {
  const root = $("#study-instructions");
  root.replaceChildren();
  for (const question of state.instructions.research_questions) {
    root.append(element("h3", question.label));
    const text = element("div");
    CorpusMarkdown.render(text, question.text);
    root.append(text);
  }
  for (const guideline of state.instructions.guidelines) {
    root.append(element("h3", guideline.title));
    const text = element("div");
    CorpusMarkdown.render(text, guideline.text);
    root.append(text);
  }
  if (!root.childNodes.length)
    root.append(element("p", "No study instructions have been published yet."));
  $("#instructions-dialog").showModal();
};
$("#open-book").onclick = () => {
  $("#book-yaml").value = state.yaml;
  $("#book-status").textContent = "";
  $("#book-dialog").showModal();
};
$("#save-book").onclick = async () => {
  try {
    await api("/api/codebook/", {
      revision: state.revision,
      yaml: $("#book-yaml").value,
    });
    await reload();
    $("#book-dialog").close();
    status("Codebook saved");
  } catch (e) {
    $("#book-status").textContent = e.message;
  }
};
function openCode(code) {
  editingCode = code?.id || null;
  $("#code-dialog-title").textContent = code ? "Edit concept" : "Add code";
  $("#code-name").value = code?.name || "";
  $("#code-kind").value = code?.kind || "code";
  const palette = [
    "#e9a8b4",
    "#a8c7e9",
    "#c3a8e9",
    "#a8e9b5",
    "#e9c8a8",
    "#e9e0a8",
    "#a8e2e9",
    "#dfb0db",
  ];
  $("#code-color").value = code
    ? state.colors[code.id] || "#d8e4cf"
    : palette[
        state.codebook.codes.filter((c) => c.kind === "code").length %
          palette.length
      ];
  $("#code-memo").value = code?.memo || "";
  $("#code-rationale").value = code?.rationale || "";
  $("#code-archived").checked = !!code?.archived;
  $("#code-evidence").checked = false;
  $("#code-evidence").disabled = !selected;
  $("#code-status").textContent = "";
  $("#delete-code").hidden = !code;
  const parent = $("#code-parent");
  parent.replaceChildren();
  const option = element("option", "No parent");
  option.value = "";
  parent.append(option);
  for (const { code: term, depth, path } of hierarchyEntries(
    state.codebook.codes,
    editingCode,
  )) {
    const kind = term.kind === "category" ? "Category" : "Code";
    const option = element(
      "option",
      `${"\u00a0\u00a0".repeat(depth)}${term.name} (${kind})`,
    );
    option.value = term.id;
    option.title = path;
    parent.append(option);
  }
  parent.value = code?.parent || "";
  $("#code-dialog").showModal();
}
$("#new-code").onclick = () => openCode(null);
$("#close-code").onclick = () => $("#code-dialog").close();
async function saveConcept(book) {
  await api("/api/codebook/", { revision: state.revision, codebook: book });
  await reload();
  $("#code-dialog").close();
  status("Codebook saved");
}
$("#code-form").onsubmit = async (event) => {
  event.preventDefault();
  const book = structuredClone(state.codebook);
  let code = book.codes.find((c) => c.id === editingCode);
  if (!code) {
    code = { id: crypto.randomUUID(), references: [] };
    book.codes.push(code);
  }
  Object.assign(code, {
    name: $("#code-name").value,
    kind: $("#code-kind").value,
    color: $("#code-color").value,
    parent: $("#code-parent").value || null,
    memo: $("#code-memo").value,
    rationale: $("#code-rationale").value,
    archived: $("#code-archived").checked,
  });
  if ($("#code-evidence").checked && selected) {
    code.references.push({
      type: "corpus",
      document: selected.document,
      hash: selected.document_hash || documentVersion.hash,
      start: selected.start,
      end: selected.end,
      quote: selected.selected_text,
    });
  }
  try {
    await saveConcept(book);
  } catch (e) {
    $("#code-status").textContent = e.message;
  }
};
$("#delete-code").onclick = async () => {
  if (!confirm("Delete this unused concept?")) return;
  const book = structuredClone(state.codebook);
  book.codes = book.codes.filter((c) => c.id !== editingCode);
  try {
    await saveConcept(book);
  } catch (e) {
    $("#code-status").textContent = e.message;
  }
};
// Reading is a presentation mode over the same assigned, pinned documents.
function readingItems() {
  return [...state.assignments]
    .sort((a, b) => termOrder.compare(a.case, b.case) || a.id - b.id)
    .flatMap((owner) => [...owner.documents]
      .sort((a, b) => termOrder.compare(a.name, b.name) || a.id - b.id)
      .map((document) => ({ assignment: owner, document })));
}
function readingPositionKey() {
  return `${assignment?.id}:${documentVersion?.id}`;
}
function persistReadingHistory() {
  try { localStorage.setItem(readingStorageKey, JSON.stringify(readingHistory)); }
  catch { /* Storage restrictions must not prevent reading or coding. */ }
}
function rememberReadingPosition() {
  clearTimeout(positionTimer);
  if (!assignment || restoringPosition) return;
  readingHistory.last = { assignment: assignment.id, document: documentVersion?.id ?? null };
  if (documentVersion) {
    const reader = $(".reader");
    const mobile = window.matchMedia("(max-width: 720px)").matches;
    const top = reader.getBoundingClientRect().top + window.scrollY;
    const extent = mobile ? reader.offsetHeight - window.innerHeight
      : reader.scrollHeight - reader.clientHeight;
    const offset = mobile ? window.scrollY - top : reader.scrollTop;
    readingHistory.positions[readingPositionKey()] = {
      hash: documentVersion.hash,
      formatted: $("#document-view").value === "rendered",
      collapsedSections: [...collapsedReadingSections()],
      progress: Math.min(1, Math.max(0, extent > 0 ? offset / extent : 0)),
    };
  }
  persistReadingHistory();
}
function restoreReadingPosition() {
  restoringPosition = true;
  const generation = ++positionGeneration;
  const position = readingHistory.positions[readingPositionKey()];
  const progress = documentVersion && position?.hash === documentVersion.hash &&
    typeof position.progress === "number" && Number.isFinite(position.progress)
    ? Math.max(0, Math.min(1, position.progress)) : 0;
  if (assignment) {
    readingHistory.last = { assignment: assignment.id, document: documentVersion?.id ?? null };
    persistReadingHistory();
  }
  requestAnimationFrame(() => {
    if (generation !== positionGeneration) return;
    const reader = $(".reader");
    if (window.matchMedia("(max-width: 720px)").matches) {
      // Leave the toolbar visible when starting a document.
      window.scrollTo(0, progress ? reader.getBoundingClientRect().top + window.scrollY +
        progress * Math.max(0, reader.offsetHeight - window.innerHeight) : 0);
    } else reader.scrollTop = progress * Math.max(0, reader.scrollHeight - reader.clientHeight);
    requestAnimationFrame(() => {
      if (generation === positionGeneration) restoringPosition = false;
    });
  });
}
async function switchWorkspaceMode(read) {
  if (!state || busy || readingMode === read) return;
  if (read && hasUnsavedAnnotation()) {
    if (!editing) {
      if (!confirm("Discard this unsaved annotation and switch to reading?")) return;
    } else {
      clearTimeout(autosaveTimer);
      if (!await saveAnnotation({ ...selected, id: editing,
        codes: [...chosenCodes], memo: $("#memo").value }, true)) return;
    }
  }
  clearTimeout(autosaveTimer);
  rememberReadingPosition();
  selected = null;
  editing = null;
  chosenCodes.clear();
  $("#memo").value = "";
  readingMode = read;
  $("#reading-options").open = !read;
  render();
}
function browseReadingItems() {
  const root = $("#reading-items");
  root.replaceChildren();
  const query = $("#reading-search").value.trim().toLocaleLowerCase();
  const items = readingItems();
  for (const owner of [...state.assignments].sort((a, b) => termOrder.compare(a.case, b.case) || a.id - b.id)) {
    const matches = items.filter((item) => item.assignment === owner &&
      `${owner.case} ${item.document.name}`.toLocaleLowerCase().includes(query));
    if (!matches.length && (owner.documents.length || !owner.case.toLocaleLowerCase().includes(query))) continue;
    const group = element("section");
    group.append(element("h3", owner.case));
    if (!owner.documents.length) {
      const empty = element("button", "No text documents assigned", "secondary");
      empty.onclick = () => { $("#reading-browser").close(); openDocument(owner, undefined); };
      group.append(empty);
    }
    for (const item of matches) {
      const button = element("button", item.document.name, "secondary");
      if (owner === assignment && item.document.id === documentVersion?.id)
        button.setAttribute("aria-current", "page");
      button.onclick = () => {
        $("#reading-browser").close();
        openDocument(owner, item.document);
      };
      group.append(button);
    }
    root.append(group);
  }
  if (!root.childElementCount) root.append(element("p", "No items match your search."));
}
$("#read-mode").onclick = () => switchWorkspaceMode(true);
$("#code-mode").onclick = () => switchWorkspaceMode(false);
$("#browse-items").onclick = () => {
  $("#reading-search").value = "";
  browseReadingItems();
  $("#reading-browser").showModal();
  $("#reading-search").focus();
};
$("#reading-search").oninput = browseReadingItems;
for (const [id, delta] of [["previous-item", -1], ["next-item", 1]]) {
  $(`#${id}`).onclick = () => {
    if (busy) return;
    const items = readingItems();
    const index = items.findIndex((item) => item.assignment === assignment && item.document.id === documentVersion?.id);
    const next = index < 0 && delta > 0 ? items[0] : items[index + delta];
    if (next) openDocument(next.assignment, next.document);
  };
}
for (const target of [$(".reader"), window]) target.addEventListener("scroll", () => {
  if (restoringPosition) return;
  clearTimeout(positionTimer);
  positionTimer = setTimeout(rememberReadingPosition, 150);
}, { passive: true });
reload().catch((e) => status(e.message, true));
// Changes to an existing annotation save after a brief pause.
let autosaveTimer;
function scheduleAutosave() {
  clearTimeout(autosaveTimer);
  if (readingMode || !editing || !selected || assignment?.locked) return;
  const identity = editing,
    caseId = assignment.id;
  status("Unsaved changes…");
  autosaveTimer = setTimeout(() => {
    if (editing === identity && assignment.id === caseId && !busy) {
      saveAnnotation(
        {
          ...selected,
          id: editing,
          codes: [...chosenCodes],
          memo: $("#memo").value,
        },
        true,
      );
    } else if (editing === identity && assignment.id === caseId) {
      scheduleAutosave();
    }
  }, 900);
}
$("#memo").addEventListener("input", () => {
  renderText();
  renderDraftStatus();
  scheduleAutosave();
});
$("#code-tree").addEventListener("change", scheduleAutosave);

window.addEventListener("beforeunload", (event) => {
  rememberReadingPosition();
  const memoDirty = [
    ...document.querySelectorAll("#memo-editors textarea"),
  ].some((input) => input.value !== input.dataset.savedValue);
  const yamlDirty =
    $("#book-dialog").open && $("#book-yaml").value !== state?.yaml;
  if (busy || hasUnsavedAnnotation() || memoDirty || yamlDirty) {
    event.preventDefault();
    event.returnValue = "";
  }
});
function confirmMemoClose(event) {
  const inputs = [...document.querySelectorAll("#memo-editors textarea")];
  if (!inputs.some((input) => input.value !== input.dataset.savedValue)) return;
  if (!confirm("Discard unsaved memo edits?")) event.preventDefault();
  else for (const input of inputs) input.value = input.dataset.savedValue;
}
$("#memo-dialog").addEventListener("cancel", confirmMemoClose);
$("#memo-dialog form[method=dialog]").addEventListener(
  "submit",
  confirmMemoClose,
);
