const primary = document.querySelector("#primary");
const secondary = document.querySelector("#secondary");
const editor = document.querySelector("#editor");
const list = document.querySelector("#pages");
const message = document.querySelector("#message");
const download = document.querySelector("#download");
const submit = document.querySelector("#submit");
const language = document.querySelector("#language");
const insertOptions = document.querySelector("#insert-options");
const insertRanges = document.querySelector("#insert-ranges");
const insertPosition = document.querySelector("#insert-position");
const PAGE_WINDOW = 24;
const MAX_VISUAL_PAGES = 1000;
list.classList.add("pdf-organize-list");

let lang = localStorage.getItem("i-love-open-converter-language") === "pt-BR" ? "pt-BR" : "en";
let pages = [];
let primaryPages = [];
let files = [];
let primaryPageCount = 0;
let secondaryCount = 0;
let revision = 0;
let submitting = false;
let observer = null;
const thumbnailCache = new WeakMap();

const words = {
  "pt-BR": {
    page: "Página",
    primaryFile: "PDF principal",
    insertedFile: "PDF inserido",
    output: "Saída {position}",
    moveUp: "Mover saída {position} para cima",
    moveDown: "Mover saída {position} para baixo",
    remove: "Remover saída {position}",
    loading: "Lendo PDF…",
    tooManyPages: "O organizador visual aceita PDFs com até 1.000 páginas. Divida o arquivo em partes menores para organizar.",
    queued: "Processando…",
    error: "Não foi possível ler ou processar o PDF. Confira os arquivos e tente novamente.",
    rangeError: "Confira os intervalos e a posição das páginas inseridas.",
    tooManyOutputPages: "A lista de saída pode ter até 1.000 páginas. Remova algumas antes de inserir mais.",
    duplicatePage: "Essa página já está na lista de saída.",
    empty: "Nenhuma página está na lista. Restaure as páginas do PDF principal ou insira páginas de outro PDF.",
    restore: "Restaurar páginas do PDF principal",
    restored: "Páginas do PDF principal restauradas. Você ainda pode inserir páginas do segundo PDF.",
    moved: "A saída {position} foi movida para a posição {newPosition}.",
    removed: "A saída {position} foi removida.",
    inserted: "Páginas inseridas na posição {position}.",
    previewAlt: "Prévia da página {page}",
    previewUnavailable: "Algumas miniaturas não puderam ser carregadas; os controles de ordem continuam disponíveis.",
    done: "Seu PDF está pronto.",
  },
  en: {
    page: "Page",
    primaryFile: "Main PDF",
    insertedFile: "Inserted PDF",
    output: "Output {position}",
    moveUp: "Move output {position} up",
    moveDown: "Move output {position} down",
    remove: "Remove output {position}",
    loading: "Reading PDF…",
    tooManyPages: "Visual organization supports PDFs with up to 1,000 pages. Split larger files into smaller parts to organize them.",
    queued: "Processing…",
    error: "Could not read or process the PDF. Check the files and try again.",
    rangeError: "Check the inserted page ranges and output position.",
    tooManyOutputPages: "The output list can contain up to 1,000 pages. Remove some pages before inserting more.",
    duplicatePage: "That page is already in the output list.",
    empty: "No pages are in the list. Restore pages from the main PDF or insert pages from another PDF.",
    restore: "Restore pages from the main PDF",
    restored: "Main PDF pages restored. You can still insert pages from the second PDF.",
    moved: "Output {position} moved to position {newPosition}.",
    removed: "Output {position} removed.",
    inserted: "Pages inserted at position {position}.",
    previewAlt: "Preview of page {page}",
    previewUnavailable: "Some thumbnails could not load; the order controls are still available.",
    done: "Your PDF is ready.",
  },
};

const t = (key, values = {}) => Object.entries(values).reduce(
  (text, [name, value]) => text.replaceAll(`{${name}}`, String(value)),
  words[lang][key] || key,
);

const emptyState = document.createElement("div");
emptyState.className = "pdf-organize-empty";
emptyState.hidden = true;
const emptyText = document.createElement("p");
const restore = document.createElement("button");
restore.id = "restore";
restore.type = "button";
restore.className = "secondary-button";
restore.addEventListener("click", () => {
  pages = primaryPages.map(([fileNumber, pageNumber]) => [fileNumber, pageNumber]);
  download.hidden = true;
  message.textContent = "";
  render();
  announce(words[lang].restored);
  list.querySelector("button:not(:disabled)")?.focus();
});
emptyState.append(emptyText, restore);
editor.insertBefore(emptyState, list);

const pageStatus = document.createElement("p");
pageStatus.className = "sr-only";
pageStatus.setAttribute("role", "status");
pageStatus.setAttribute("aria-live", "polite");
editor.insertBefore(pageStatus, list);

const instructions = editor.querySelector(":scope > p");
if (instructions) {
  instructions.dataset.pt = "Arraste as miniaturas para ordenar; use os botões para mover páginas pelo teclado. A prévia mostra a ordem do resultado.";
  instructions.dataset.en = "Drag thumbnails to reorder; use the buttons to move pages with a keyboard. The preview shows the output order.";
}

function announce(text) {
  pageStatus.textContent = "";
  requestAnimationFrame(() => { pageStatus.textContent = text; });
}

function pageKey(page) {
  return `${page[0]}:${page[1]}`;
}

function thumbnailState(file) {
  let state = thumbnailCache.get(file);
  if (!state) {
    state = { pages: new Map(), loadedWindows: new Set(), pendingWindows: new Map(), failedWindows: new Set() };
    thumbnailCache.set(file, state);
  }
  return state;
}

function updateThumbnails(file, state) {
  for (const card of list.querySelectorAll(".pdf-organize-page")) {
    const fileNumber = Number(card.dataset.fileNumber);
    const pageNumber = Number(card.dataset.pageNumber);
    if (files[fileNumber - 1] !== file) continue;
    const source = state.pages.get(pageNumber);
    if (source) {
      const image = card.querySelector(".pdf-organize-preview img");
      image.src = source;
      image.classList.add("is-loaded");
      card.querySelector(".pdf-organize-preview-placeholder").hidden = true;
      card.querySelector(".pdf-organize-preview").classList.remove("is-unavailable");
    }
  }
}

async function loadThumbnailWindow(file, pageNumber) {
  const state = thumbnailState(file);
  const start = Math.floor((pageNumber - 1) / PAGE_WINDOW) * PAGE_WINDOW + 1;
  if (state.loadedWindows.has(start) || state.failedWindows.has(start)) return;
  if (state.pendingWindows.has(start)) return state.pendingWindows.get(start);

  const body = new FormData();
  body.append("files", file, file.name);
  body.append("start", String(start));
  body.append("count", String(PAGE_WINDOW));
  const request = (async () => {
    try {
      const response = await fetch("/api/pdf/thumbnails", { method: "POST", body });
      if (!response.ok) throw new Error("thumbnail request failed");
      const result = await response.json();
      for (const item of result.thumbnails || []) state.pages.set(item.page, item.src);
      state.loadedWindows.add(start);
      updateThumbnails(file, state);
    } catch {
      state.failedWindows.add(start);
      for (const card of list.querySelectorAll(".pdf-organize-page")) {
        if (files[Number(card.dataset.fileNumber) - 1] === file) {
          card.querySelector(".pdf-organize-preview").classList.add("is-unavailable");
        }
      }
      announce(words[lang].previewUnavailable);
    } finally {
      state.pendingWindows.delete(start);
    }
  })();
  state.pendingWindows.set(start, request);
  return request;
}

function movePage(fromIndex, toIndex) {
  if (toIndex < 0 || toIndex >= pages.length || fromIndex === toIndex) return;
  const moved = pages[fromIndex];
  const next = [...pages];
  next.splice(fromIndex, 1);
  next.splice(toIndex, 0, moved);
  pages = next;
  download.hidden = true;
  message.textContent = "";
  announce(t("moved", { position: fromIndex + 1, newPosition: toIndex + 1 }));
  render({ focusKey: pageKey(moved), focusAction: toIndex > fromIndex ? "down" : "up" });
}

function bindPageDrag(handle, fromIndex) {
  handle.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || submitting) return;
    if (event.pointerType === "mouse") event.preventDefault();
    const startX = event.clientX;
    const startY = event.clientY;
    let dragging = false;
    let targetIndex = fromIndex;
    const cards = Array.from(list.querySelectorAll(".pdf-organize-page"));
    const findTarget = (clientY) => {
      for (const [index, card] of cards.entries()) {
        const rect = card.getBoundingClientRect();
        if (clientY < rect.top + rect.height / 2) return index;
      }
      return cards.length;
    };
    const onMove = (moveEvent) => {
      if (!dragging && Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY) < 6) return;
      dragging = true;
      handle.closest(".pdf-organize-page")?.classList.add("is-dragging");
      const bounds = list.getBoundingClientRect();
      if (moveEvent.clientY < bounds.top + 36) list.scrollTop -= 14;
      else if (moveEvent.clientY > bounds.bottom - 36) list.scrollTop += 14;
      const insertionIndex = findTarget(moveEvent.clientY);
      targetIndex = insertionIndex > fromIndex ? insertionIndex - 1 : insertionIndex;
      cards.forEach((card, index) => card.classList.toggle("is-drop-target", index === targetIndex));
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      handle.closest(".pdf-organize-page")?.classList.remove("is-dragging");
      cards.forEach((card) => card.classList.remove("is-drop-target"));
      if (dragging) movePage(fromIndex, targetIndex);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  });
}

function render({ focusKey = null, focusAction = null, focusRestore = false } = {}) {
  if (observer) observer.disconnect();
  observer = null;
  list.replaceChildren();
  pages.forEach((page, index) => {
    const fileNumber = page[0];
    const pageNumber = page[1];
    const file = files[fileNumber - 1];
    if (!file) return;

    const card = document.createElement("li");
    card.className = "pdf-organize-page";
    card.dataset.pageKey = pageKey(page);
    card.dataset.fileNumber = String(fileNumber);
    card.dataset.pageNumber = String(pageNumber);

    const preview = document.createElement("div");
    preview.className = "pdf-organize-preview";
    const image = document.createElement("img");
    image.alt = t("previewAlt", { page: pageNumber });
    image.loading = "lazy";
    image.decoding = "async";
    image.draggable = false;
    const cached = thumbnailState(file).pages.get(pageNumber);
    if (cached) {
      image.src = cached;
      image.classList.add("is-loaded");
    }
    const previewPlaceholder = document.createElement("span");
    previewPlaceholder.className = "pdf-organize-preview-placeholder";
    previewPlaceholder.textContent = "PDF";
    previewPlaceholder.hidden = Boolean(cached);
    preview.append(image, previewPlaceholder);

    const details = document.createElement("div");
    details.className = "pdf-organize-details";
    const position = document.createElement("strong");
    position.className = "pdf-organize-order";
    position.textContent = t("output", { position: index + 1 });
    const source = document.createElement("span");
    source.className = "pdf-organize-source";
    source.textContent = `${file.name} · ${words[lang].page} ${pageNumber}`;
    details.append(position, source);

    const controls = document.createElement("div");
    controls.className = "pdf-organize-controls";
    const dragHandle = document.createElement("span");
    dragHandle.className = "pdf-organize-drag-handle";
    dragHandle.textContent = "⋮⋮";
    dragHandle.setAttribute("aria-hidden", "true");
    bindPageDrag(dragHandle, index);
    controls.append(dragHandle);

    for (const [action, delta, key] of [["up", -1, "moveUp"], ["down", 1, "moveDown"]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.action = action;
      button.textContent = delta < 0 ? "↑" : "↓";
      button.setAttribute("aria-label", t(key, { position: index + 1 }));
      button.disabled = submitting || index + delta < 0 || index + delta >= pages.length;
      button.addEventListener("click", () => movePage(index, index + delta));
      controls.append(button);
    }

    const remove = document.createElement("button");
    remove.type = "button";
    remove.dataset.action = "remove";
    remove.textContent = "×";
    remove.setAttribute("aria-label", t("remove", { position: index + 1 }));
    remove.disabled = submitting;
    remove.addEventListener("click", () => {
      pages.splice(index, 1);
      download.hidden = true;
      message.textContent = "";
      announce(t("removed", { position: index + 1 }));
      if (!pages.length) {
        render({ focusRestore: true });
        return;
      }
      const focusPage = pages[Math.min(index, pages.length - 1)];
      render({ focusKey: pageKey(focusPage), focusAction: "remove" });
    });
    controls.append(remove);
    card.append(preview, details, controls);
    list.append(card);
  });

  const isEmpty = pages.length === 0 && files.length > 0;
  emptyState.hidden = !isEmpty;
  emptyText.textContent = words[lang].empty;
  restore.textContent = words[lang].restore;
  restore.hidden = !isEmpty;
  submit.disabled = submitting || pages.length === 0;

  if (typeof IntersectionObserver !== "undefined" && pages.length) {
    observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const card = entry.target;
        const file = files[Number(card.dataset.fileNumber) - 1];
        void loadThumbnailWindow(file, Number(card.dataset.pageNumber));
      }
    }, { root: list, rootMargin: "220px" });
    for (const card of list.querySelectorAll(".pdf-organize-page")) observer.observe(card);
  } else if (pages.length) {
    for (const page of pages.slice(0, PAGE_WINDOW)) {
      void loadThumbnailWindow(files[page[0] - 1], page[1]);
    }
  }

  if (focusRestore) restore.focus();
  else if (focusKey) {
    const card = Array.from(list.children).find((item) => item.dataset.pageKey === focusKey);
    const target = card?.querySelector(`button[data-action="${focusAction}"]`);
    if (target && !target.disabled) target.focus();
    else card?.querySelector("button:not(:disabled)")?.focus();
  }
}

function localize() {
  language.value = lang;
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-pt][data-en]").forEach((element) => {
    element.textContent = lang === "en" ? element.dataset.en : element.dataset.pt;
  });
  render();
}

language.addEventListener("change", () => {
  lang = language.value;
  localStorage.setItem("i-love-open-converter-language", lang);
  localize();
});

async function addFile(file, isPrimary) {
  const current = ++revision;
  if (isPrimary) {
    files = [];
    pages = [];
    primaryPages = [];
    primaryPageCount = 0;
    secondaryCount = 0;
    secondary.value = "";
    insertOptions.hidden = true;
    editor.hidden = true;
    submit.disabled = true;
    render();
  }
  if (!file) return;

  message.textContent = words[lang].loading;
  submit.disabled = true;
  download.hidden = true;
  const body = new FormData();
  body.append("files", file, file.name);
  try {
    const response = await fetch("/api/pdf/pages", { method: "POST", body });
    const result = await response.json();
    if (!response.ok || !Number.isInteger(result.page_count) || result.page_count < 1) throw new Error();
    if (current !== revision) return;
    if (result.page_count > MAX_VISUAL_PAGES) {
      message.textContent = words[lang].tooManyPages;
      if (!isPrimary) secondary.value = "";
      return;
    }
    if (isPrimary) {
      files = [file];
      primaryPageCount = result.page_count;
      primaryPages = Array.from({ length: primaryPageCount }, (_, index) => [1, index + 1]);
      pages = primaryPages.map((page) => [...page]);
    } else {
      if (!files[0]) throw new Error();
      pages = pages.filter(([fileNumber]) => fileNumber === 1);
      files = [files[0], file];
      secondaryCount = result.page_count;
      insertRanges.value = secondaryCount === 1 ? "1" : `1-${secondaryCount}`;
      insertPosition.value = String(pages.length + 1);
      insertOptions.hidden = false;
    }
    editor.hidden = false;
    message.textContent = "";
    render();
  } catch {
    if (current === revision) {
      message.textContent = words[lang].error;
      if (!isPrimary) secondary.value = "";
    }
  } finally {
    if (current === revision) submit.disabled = pages.length === 0;
  }
}

function parsePageRanges(value, maxPage) {
  if (!value.trim()) return null;
  const pages = [];
  const seen = new Set();
  for (const part of value.split(",")) {
    const match = part.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
    if (!match) return null;
    const first = Number(match[1]);
    const last = Number(match[2] || first);
    if (first < 1 || last < first || last > maxPage) return null;
    for (let pageNumber = first; pageNumber <= last; pageNumber++) {
      if (pages.length >= MAX_VISUAL_PAGES) return null;
      if (seen.has(pageNumber)) return null;
      seen.add(pageNumber);
      pages.push(pageNumber);
    }
  }
  return pages;
}

document.querySelector("#insert").addEventListener("click", () => {
  const position = Number(insertPosition.value);
  const selected = parsePageRanges(insertRanges.value, secondaryCount);
  if (!Number.isInteger(position) || position < 1 || position > pages.length + 1 || !selected) {
    message.textContent = words[lang].rangeError;
    return;
  }
  const existing = new Set(pages.filter(([fileNumber]) => fileNumber === 2).map((page) => page[1]));
  if (selected.some((pageNumber) => existing.has(pageNumber))) {
    message.textContent = words[lang].duplicatePage;
    return;
  }
  if (pages.length + selected.length > MAX_VISUAL_PAGES) {
    message.textContent = words[lang].tooManyOutputPages;
    return;
  }
  const inserted = selected.map((pageNumber) => [2, pageNumber]);
  pages = [...pages.slice(0, position - 1), ...inserted, ...pages.slice(position - 1)];
  download.hidden = true;
  message.textContent = "";
  announce(t("inserted", { position }));
  render();
});

primary.addEventListener("change", () => addFile(primary.files[0], true));
secondary.addEventListener("change", () => addFile(secondary.files[0], false));

submit.addEventListener("click", async () => {
  if (!pages.length) {
    message.textContent = words[lang].empty;
    render({ focusRestore: true });
    return;
  }
  const body = new FormData();
  body.append("operation", "pdf.organize");
  body.append("options", JSON.stringify({ pages }));
  files.forEach((file) => body.append("files", file, file.name));

  submitting = true;
  primary.disabled = true;
  secondary.disabled = true;
  language.disabled = true;
  insertOptions.querySelectorAll("input,button").forEach((element) => { element.disabled = true; });
  download.hidden = true;
  message.textContent = words[lang].queued;
  render();
  try {
    const response = await fetch("/api/jobs", { method: "POST", body });
    const job = await response.json();
    if (!response.ok) throw new Error();
    while (true) {
      await new Promise((resolve) => setTimeout(resolve, 800));
      const result = await fetch(job.status_url);
      const state = await result.json();
      if (!result.ok || state.state === "failed") throw new Error();
      if (state.state === "succeeded") {
        download.href = state.download_url;
        download.hidden = false;
        message.textContent = words[lang].done;
        break;
      }
    }
  } catch {
    message.textContent = words[lang].error;
  } finally {
    submitting = false;
    primary.disabled = false;
    secondary.disabled = false;
    language.disabled = false;
    insertOptions.querySelectorAll("input,button").forEach((element) => { element.disabled = false; });
    render();
  }
});

localize();
