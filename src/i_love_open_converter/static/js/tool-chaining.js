(() => {
  const DB_NAME = "ilovepdf-handoff";
  const STORE_NAME = "files";
  const RECORD_KEY = "pending";
  const MAX_AGE_MS = 5 * 60 * 1000;

  const PDF_SUGGESTIONS = [
    { tool: "pdf.compress", href: "/?tool=pdf.compress", pt: "Comprimir PDF", en: "Compress PDF" },
    { tool: "pdf.rotate", href: "/?tool=pdf.rotate", pt: "Girar PDF", en: "Rotate PDF" },
    { tool: "pdf.split", href: "/?tool=pdf.split", pt: "Dividir PDF", en: "Split PDF" },
    { tool: "pdf.watermark", href: "/tools/pdf-watermark", pt: "Marca d'água", en: "Watermark" },
    { tool: "pdf.protect", href: "/tools/pdf-protect", pt: "Proteger PDF", en: "Protect PDF" },
  ];

  const RASTER_SUGGESTIONS = [
    { tool: "image.resize", href: "/?tool=image.resize", pt: "Redimensionar", en: "Resize" },
    { tool: "image.crop", href: "/?tool=image.crop", pt: "Recortar", en: "Crop" },
    { tool: "image.compress", href: "/?tool=image.compress", pt: "Comprimir", en: "Compress" },
    { tool: "image.to_pdf", href: "/?tool=image.to_pdf", pt: "Imagens para PDF", en: "Images to PDF" },
  ];

  const GIF_SUGGESTIONS = [
    { tool: "image.convert", href: "/?tool=image.convert", pt: "Converter imagem", en: "Convert image" },
    { tool: "image.to_pdf", href: "/?tool=image.to_pdf", pt: "Imagens para PDF", en: "Images to PDF" },
  ];

  const SVG_SUGGESTIONS = [
    { tool: "image.from_svg", href: "/?tool=image.from_svg", pt: "Converter de SVG", en: "Convert from SVG" },
  ];

  const DOCUMENT_SUGGESTIONS = {
    docx: [{ tool: "office.word_to_pdf", href: "/tools/office-to-pdf/word", pt: "Word para PDF", en: "Word to PDF" }],
    xlsx: [{ tool: "office.excel_to_pdf", href: "/tools/office-to-pdf/excel", pt: "Excel para PDF", en: "Excel to PDF" }],
    pptx: [{ tool: "office.powerpoint_to_pdf", href: "/tools/office-to-pdf/powerpoint", pt: "PowerPoint para PDF", en: "PowerPoint to PDF" }],
  };

  const HEADINGS = {
    "pt-BR": "Continuar com outra ferramenta",
    en: "Continue with another tool",
  };

  const FALLBACK_MESSAGES = {
    "pt-BR": {
      message: "Não foi possível transferir o arquivo automaticamente. Baixe o resultado acima e envie-o na ferramenta escolhida.",
      action: "Abrir a ferramenta para enviar o arquivo",
    },
    en: {
      message: "We couldn't transfer this file automatically. Download the result above, then upload it in the selected tool.",
      action: "Open the tool to upload the file",
    },
  };

  function openDb() {
    return new Promise((resolve, reject) => {
      if (typeof indexedDB === "undefined") {
        reject(new Error("indexedDB unavailable"));
        return;
      }
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) db.createObjectStore(STORE_NAME);
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function saveHandoff(file) {
    const db = await openDb();
    try {
      await new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).put(
          { file, name: file.name, type: file.type, createdAt: Date.now() },
          RECORD_KEY,
        );
        tx.oncomplete = resolve;
        tx.onerror = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
  }

  async function consumeHandoff() {
    try {
      const db = await openDb();
      try {
        const record = await new Promise((resolve, reject) => {
          const tx = db.transaction(STORE_NAME, "readwrite");
          const store = tx.objectStore(STORE_NAME);
          const getReq = store.get(RECORD_KEY);
          getReq.onsuccess = () => {
            store.delete(RECORD_KEY);
            resolve(getReq.result || null);
          };
          getReq.onerror = () => reject(getReq.error);
        });
        if (!record || !record.file || Date.now() - (record.createdAt || 0) >= MAX_AGE_MS) {
          return null;
        }
        return record.file instanceof File
          ? record.file
          : new File([record.file], record.name || "document", { type: record.type || "" });
      } finally {
        db.close();
      }
    } catch {
      return null;
    }
  }

  async function clearHandoff() {
    try {
      const db = await openDb();
      try {
        await new Promise((resolve) => {
          const tx = db.transaction(STORE_NAME, "readwrite");
          tx.objectStore(STORE_NAME).delete(RECORD_KEY);
          tx.oncomplete = resolve;
          tx.onerror = resolve;
        });
      } finally {
        db.close();
      }
    } catch {
      // Ignore unavailable IndexedDB
    }
  }

  function suggestNextTools(filename, currentTool) {
    const ext = (filename || "").split(".").pop()?.toLowerCase() || "";
    const pool = ext === "pdf"
      ? PDF_SUGGESTIONS
      : ["jpg", "jpeg", "png", "webp"].includes(ext)
        ? RASTER_SUGGESTIONS
        : ext === "gif"
          ? GIF_SUGGESTIONS
          : ext === "svg"
            ? SVG_SUGGESTIONS
            : DOCUMENT_SUGGESTIONS[ext] || [];
    const enabled = new Set((document.body.dataset.enabledOperations || "").split(","));
    return pool.filter((item) => item.tool !== currentTool && enabled.has(item.tool)).slice(0, 4);
  }

  function renderNextTools({
    container,
    downloadUrl,
    filename,
    currentTool,
    lang = "pt-BR",
    onSelectHomeTool,
  }) {
    if (!container) return;
    container.replaceChildren();
    if (downloadUrl && /\.zip$/i.test(filename)) {
      const message = document.createElement("p");
      message.textContent = lang === "en"
        ? "Download the ZIP and extract it on your device. In the next tool, select the extracted files you want to use."
        : "Baixe o ZIP e extraia os arquivos no seu dispositivo. Na próxima ferramenta, selecione os arquivos extraídos que deseja usar.";
      container.append(message);
      container.hidden = false;
      return;
    }
    const suggestions = suggestNextTools(filename, currentTool);
    if (!suggestions.length || !downloadUrl) {
      container.hidden = true;
      return;
    }

    const currentLang = lang === "en" ? "en" : "pt-BR";
    const heading = document.createElement("span");
    heading.className = "next-tools-title";
    heading.textContent = HEADINGS[currentLang];

    const list = document.createElement("div");
    list.className = "next-tools-list";

    function renderManualFallback(item) {
      const copy = FALLBACK_MESSAGES[currentLang];
      const message = document.createElement("p");
      message.className = "next-tool-manual-fallback";
      message.setAttribute("role", "status");
      message.setAttribute("aria-live", "polite");
      message.textContent = copy.message;
      const destination = document.createElement("a");
      destination.className = "next-tool-manual-link";
      destination.href = item.href;
      destination.textContent = copy.action;
      container.replaceChildren(message, destination);
      container.hidden = false;
      destination.focus();
    }

    for (const item of suggestions) {
      const link = document.createElement("a");
      link.className = "next-tool-pill";
      link.href = item.href;
      link.dataset.nextTool = item.tool;
      link.textContent = currentLang === "en" ? item.en : item.pt;
      link.addEventListener("click", async (event) => {
        event.preventDefault();
        if (link.dataset.handoffStarted === "true") return;
        list.querySelectorAll(".next-tool-pill").forEach((option) => {
          option.dataset.handoffStarted = "true";
          option.setAttribute("aria-disabled", "true");
          option.tabIndex = -1;
        });
        link.setAttribute("aria-busy", "true");
        try {
          const resolvedDownload = new URL(downloadUrl, window.location.href);
          if (resolvedDownload.origin !== window.location.origin) throw new Error("cross-origin download");
          const res = await fetch(resolvedDownload.href, { credentials: "same-origin", redirect: "error" });
          if (!res.ok) throw new Error("fetch failed");
          if (new URL(res.url, window.location.href).origin !== window.location.origin) throw new Error("cross-origin response");
          const blob = await res.blob();
          const file = new File([blob], filename || "output", { type: blob.type || "" });
          if (onSelectHomeTool && item.href.startsWith("/?tool=")) {
            onSelectHomeTool(item.tool, file);
            return;
          }
          await saveHandoff(file);
          window.location.assign(item.href);
        } catch {
          await clearHandoff();
          renderManualFallback(item);
        }
      });
      list.append(link);
    }

    container.append(heading, list);
    container.hidden = false;
  }

  function populateFileInput(input, file) {
    if (!input || !file || typeof DataTransfer === "undefined") return false;
    const transfer = new DataTransfer();
    transfer.items.add(file);
    input.files = transfer.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  window.ToolChaining = {
    suggestNextTools,
    renderNextTools,
    saveHandoff,
    consumeHandoff,
    clearHandoff,
    populateFileInput,
  };
})();
