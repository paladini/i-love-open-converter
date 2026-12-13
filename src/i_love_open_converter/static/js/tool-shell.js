(() => {
  window.__ilovepdfDropzoneReady = true;
  document.querySelectorAll(".pdf-upload").forEach((zone) => {
    const input = zone.querySelector('input[type="file"]') || document.getElementById(zone.getAttribute("for") || "");
    if (!input) return;
    for (const eventName of ["dragenter", "dragover"]) {
      zone.addEventListener(eventName, (event) => {
        event.preventDefault();
        zone.classList.add("dragover");
      });
    }
    for (const eventName of ["dragleave", "drop"]) {
      zone.addEventListener(eventName, (event) => {
        event.preventDefault();
        zone.classList.remove("dragover");
      });
    }
    zone.addEventListener("drop", (event) => {
      const incoming = Array.from(event.dataTransfer?.files || []);
      if (!incoming.length || input.disabled) return;
      const transfer = new DataTransfer();
      const files = input.multiple ? incoming : [incoming[0]];
      files.forEach((file) => transfer.items.add(file));
      input.files = transfer.files;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  const resultLinks = Array.from(document.querySelectorAll("#download-link, #office-download, #download"));
  const fileInput = document.querySelector('input[type="file"]');
  const main = document.querySelector("main");
  let chainingPromise = null;

  function getToolChaining() {
    if (window.ToolChaining) return Promise.resolve(window.ToolChaining);
    if (!chainingPromise) {
      chainingPromise = new Promise((resolve) => {
        const script = document.createElement("script");
        script.src = "/static/js/tool-chaining.js";
        script.onload = () => resolve(window.ToolChaining || null);
        script.onerror = () => resolve(null);
        document.head.append(script);
      });
    }
    return chainingPromise;
  }

  function sameOriginUrl(value) {
    try {
      const url = new URL(value, window.location.href);
      return url.origin === window.location.origin ? url : null;
    } catch {
      return null;
    }
  }

  function statusUrlFor(downloadUrl) {
    const url = sameOriginUrl(downloadUrl);
    const match = url?.pathname.match(/^\/api\/jobs\/([^/]+)\/download$/);
    return match ? new URL(`/api/jobs/${match[1]}`, window.location.origin).href : null;
  }

  function currentTool() {
    const officeFamily = document.querySelector("#office-form")?.dataset.family;
    if (officeFamily && ["word", "excel", "powerpoint"].includes(officeFamily)) {
      return `office.${officeFamily}_to_pdf`;
    }
    const routeTool = main?.dataset.tool || main?.dataset.action || "";
    const mapped = {
      watermark: "pdf.watermark",
      "page-numbers": "pdf.page_numbers",
      protect: "pdf.protect",
      unlock: "pdf.unlock",
    };
    return mapped[routeTool] || routeTool || null;
  }

  function createCompletion(link) {
    const completion = document.createElement("section");
    completion.id = "dedicated-tool-result";
    completion.className = "job-result dedicated-tool-result";
    completion.setAttribute("aria-labelledby", "dedicated-tool-result-title");

    const heading = document.createElement("h2");
    heading.id = "dedicated-tool-result-title";
    heading.className = "result-summary-headline";

    const filename = document.createElement("p");
    filename.id = "result-filename";
    filename.className = "result-name";
    filename.hidden = true;

    const chooseAnother = document.createElement("button");
    chooseAnother.id = "choose-another-file";
    chooseAnother.className = "secondary-button";
    chooseAnother.type = "button";

    const nextTools = document.createElement("div");
    nextTools.id = "next-tools-bar";
    nextTools.className = "next-tools-bar";
    nextTools.hidden = true;

    const input = document.querySelector('input[type="file"]');
    const uploadStep = document.querySelector("#upload-step");
    const optionsStep = document.querySelector("#options-step");
    const continueButton = document.querySelector("#continue-button");
    chooseAnother.hidden = !input;
    chooseAnother.addEventListener("click", () => {
      if (!input || input.disabled) return;
      const backButton = document.querySelector("#back-button");
      if (uploadStep && optionsStep) uploadStep.hidden = false;
      else if (backButton) backButton.click();
      const hiddenParent = input.closest("[hidden]");
      if (hiddenParent) hiddenParent.hidden = false;
      input.click();
    });

    if (input) {
      input.addEventListener("change", () => {
        const jobStatus = document.querySelector("#job-status");
        if (jobStatus) jobStatus.hidden = true;
        resultLinks.forEach((resultLink) => { resultLink.hidden = true; });
        completion.hidden = true;
        if (uploadStep && optionsStep && continueButton && input.files.length) {
          window.setTimeout(() => {
            if (input.files.length && !uploadStep.hidden) continueButton.click();
          }, 0);
        }
      });
    }

    completion.append(heading, filename, chooseAnother, nextTools);
    const placement = link.closest("#job-status") || link;
    placement.insertAdjacentElement("afterend", completion);
    return completion;
  }

  async function readOutputFilename(downloadUrl) {
    const statusUrl = statusUrlFor(downloadUrl);
    if (!statusUrl) return "";
    try {
      const response = await fetch(statusUrl, { credentials: "same-origin", redirect: "error" });
      if (!response.ok || !sameOriginUrl(response.url)) return "";
      const job = await response.json();
      const output = Array.isArray(job.files) ? job.files[0] : null;
      return typeof output?.name === "string" ? output.name : "";
    } catch {
      return "";
    }
  }

  async function showCompletion(link) {
    const downloadUrl = sameOriginUrl(link.href);
    if (!downloadUrl) return;
    const completion = document.querySelector("#dedicated-tool-result") || createCompletion(link);
    completion.hidden = false;
    const heading = completion.querySelector("#dedicated-tool-result-title");
    const filename = completion.querySelector("#result-filename");
    const chooseAnother = completion.querySelector("#choose-another-file");
    const nextTools = completion.querySelector("#next-tools-bar");
    const lang = document.documentElement.lang === "pt-BR" ? "pt-BR" : "en";
    heading.textContent = lang === "en" ? "Your file is ready" : "Seu arquivo está pronto";
    chooseAnother.textContent = lang === "en" ? "Choose another file" : "Escolher outro arquivo";

    if (link.dataset.completionHref === downloadUrl.href && link.dataset.completionReady === "true") return;
    link.dataset.completionHref = downloadUrl.href;
    link.dataset.completionReady = "loading";
    const outputName = await readOutputFilename(downloadUrl.href);
    if (!link.isConnected || link.hidden || link.href !== downloadUrl.href) return;
    link.dataset.completionName = outputName;
    link.dataset.completionReady = "true";
    filename.textContent = outputName;
    filename.hidden = !outputName;

    const chaining = await getToolChaining();
    if (chaining) {
      chaining.renderNextTools({
        container: nextTools,
        downloadUrl: downloadUrl.href,
        filename: outputName,
        currentTool: currentTool(),
        lang,
      });
    }
  }

  const routeHasOwnHandoff = Boolean(main?.dataset.action)
    || ["watermark", "page-numbers"].includes(main?.dataset.tool || "");
  if (fileInput && !routeHasOwnHandoff) {
    void getToolChaining().then(async (chaining) => {
      const handoffFile = await chaining?.consumeHandoff();
      if (handoffFile) chaining.populateFileInput(fileInput, handoffFile);
    });
  }

  if (resultLinks.length) {
    const updateResult = (link) => {
      const completion = document.querySelector("#dedicated-tool-result");
      if (link.hidden) {
        if (completion) completion.hidden = true;
      } else {
        void showCompletion(link);
      }
    };
    const observer = new MutationObserver(() => resultLinks.forEach(updateResult));
    observer.observe(document.body, { attributes: true, subtree: true, attributeFilter: ["hidden", "href"] });
    resultLinks.forEach(updateResult);
  }
})();
