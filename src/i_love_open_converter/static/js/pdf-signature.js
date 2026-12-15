(() => {
  const main = document.querySelector("main[data-mode]");
  const mode = main?.dataset.mode;
  const form = document.querySelector("#form");
  const file = document.querySelector("#file");
  const certificate = document.querySelector("#certificate");
  const password = document.querySelector("#password");
  const language = document.querySelector("#language");
  const submit = document.querySelector("#submit");
  const message = document.querySelector("#message");
  const download = document.querySelector("#download");
  const reportDownload = document.querySelector("#report-download");
  const reportSection = document.querySelector("#report");
  const summaryElement = document.querySelector("#report-summary");
  const signatureList = document.querySelector("#signature-list");
  if (!main || !form || !file || !language || !submit || !message || !download) return;

  let lang = localStorage.getItem("i-love-open-converter-language") === "pt-BR" ? "pt-BR" : "en";
  let currentReport = null;
  const words = {
    "pt-BR": {
      selectFile: "Selecione um PDF e um certificado PKCS#12.",
      queued: "Na fila…",
      working: mode === "sign" ? "Assinando e verificando o PDF…" : "Verificando assinaturas…",
      signingDone: "PDF assinado. A integridade da nova assinatura foi verificada localmente.",
      verificationDone: "Verificação concluída. Confira os resultados abaixo.",
      noSignatures: "Nenhuma assinatura digital encontrada.",
      signingVerified: "A nova assinatura está íntegra e cobre o documento completo. A confiança do certificado não foi avaliada.",
      invalid: "Uma ou mais assinaturas têm falha de integridade criptográfica.",
      unknown: "Não foi possível determinar a integridade de uma ou mais assinaturas.",
      changed: "A assinatura está íntegra; foram detectadas alterações posteriores ou cobertura de uma revisão anterior.",
      docmdpRejected: "A análise local não permite as alterações feitas após uma assinatura de certificação.",
      intact: "Integridade criptográfica íntegra. Nenhuma alteração posterior foi detectada.",
      reportError: "O PDF foi preparado, mas o relatório de assinatura não pôde ser carregado.",
      genericError: "Não foi possível processar as assinaturas do PDF.",
      apiErrors: {
        invalid_options: "Confira os arquivos e as opções selecionadas.",
        unsupported_format: "Envie um PDF e um certificado PKCS#12 (.p12 ou .pfx).",
        file_too_large: "Um arquivo excede o limite de tamanho desta ferramenta.",
        request_too_large: "O envio excede o limite total configurado.",
        service_unavailable: "Não foi possível preparar o certificado com segurança. Tente novamente.",
        invalid_file: "O PDF é inválido ou está protegido por senha; este fluxo não aceita PDFs protegidos.",
        pdf_password_required: "Este fluxo não aceita PDFs protegidos por senha.",
        pdf_password_invalid: "Este fluxo não aceita PDFs protegidos por senha.",
      },
      signer: "Certificado",
      certificateValidity: "Validade do certificado no processamento",
      integrity: "Integridade criptográfica",
      coverage: "Cobertura",
      changes: "Alterações posteriores",
      docmdp: "Política da certificação",
      trust: "Confiança do certificado",
      values: {
        intact: "Íntegra",
        invalid: "Inválida",
        unknown: "Não determinada",
        entire_file: "Documento completo",
        signed_revision: "Revisão assinada",
        partial: "Parcial",
        none_detected: "Nenhuma detectada",
        detected: "Detectadas",
        not_evaluated: "Não avaliada",
        valid_at_processing_time: "Válido no processamento",
        allowed: "Permitida pela certificação",
        rejected: "Rejeitada pela análise local",
        not_applicable: "Sem política de certificação",
      },
    },
    en: {
      selectFile: "Select a PDF and a PKCS#12 certificate.",
      queued: "Queued…",
      working: mode === "sign" ? "Signing and verifying the PDF…" : "Checking signatures…",
      signingDone: "PDF signed. The new signature's integrity was verified locally.",
      verificationDone: "Verification complete. Review the results below.",
      noSignatures: "No digital signatures were found.",
      signingVerified: "The new signature is intact and covers the complete document. Certificate trust was not evaluated.",
      invalid: "One or more signatures have failed cryptographic integrity checks.",
      unknown: "The integrity of one or more signatures could not be determined.",
      changed: "The signature is intact; later changes were detected or it covers an earlier revision.",
      docmdpRejected: "Local analysis does not allow changes made after a certification signature.",
      intact: "Cryptographic integrity is intact. No later changes were detected.",
      reportError: "The PDF is ready, but its signature report could not be loaded.",
      genericError: "Could not process the PDF signatures.",
      apiErrors: {
        invalid_options: "Check the selected files and options.",
        unsupported_format: "Use a PDF and a PKCS#12 certificate (.p12 or .pfx).",
        file_too_large: "A file exceeds this tool's size limit.",
        request_too_large: "The upload exceeds the configured total size limit.",
        service_unavailable: "The certificate could not be prepared securely. Try again.",
        invalid_file: "The PDF is invalid or password-protected; this workflow does not support protected PDFs.",
        pdf_password_required: "This workflow does not support password-protected PDFs.",
        pdf_password_invalid: "This workflow does not support password-protected PDFs.",
      },
      signer: "Certificate",
      certificateValidity: "Certificate validity at processing time",
      integrity: "Cryptographic integrity",
      coverage: "Coverage",
      changes: "Later changes",
      docmdp: "Certification policy",
      trust: "Certificate trust",
      values: {
        intact: "Intact",
        invalid: "Invalid",
        unknown: "Undetermined",
        entire_file: "Complete document",
        signed_revision: "Signed revision",
        partial: "Partial",
        none_detected: "None detected",
        detected: "Detected",
        not_evaluated: "Not evaluated",
        valid_at_processing_time: "Valid at processing time",
        allowed: "Allowed by certification",
        rejected: "Rejected by local analysis",
        not_applicable: "No certification policy",
      },
    },
  };

  function translate() {
    document.documentElement.lang = lang;
    language.value = lang;
    document.querySelectorAll("[data-pt][data-en]").forEach((element) => {
      element.textContent = lang === "en" ? element.dataset.en : element.dataset.pt;
    });
  }

  function apiErrorMessage(error) {
    if (lang === "pt-BR") return error?.message || words[lang].genericError;
    return words[lang].apiErrors[error?.code] || words[lang].genericError;
  }

  function canSubmit() {
    const hasPdf = Boolean(file.files?.length);
    const hasCertificate = mode !== "sign" || Boolean(certificate?.files?.length);
    submit.disabled = !hasPdf || !hasCertificate;
  }

  function clearReport() {
    currentReport = null;
    reportSection.hidden = true;
    signatureList.replaceChildren();
    summaryElement.textContent = "";
    download.hidden = true;
    reportDownload.hidden = true;
  }

  function appendDetail(parent, label, value) {
    const row = document.createElement("p");
    const heading = document.createElement("strong");
    heading.textContent = `${label}: `;
    row.append(heading, document.createTextNode(value));
    parent.append(row);
  }

  function summarizeReport(report) {
    const signatures = report.signatures;
    if (!signatures.length) return words[lang].noSignatures;
    if (mode === "sign") return words[lang].signingVerified;
    if (signatures.some((item) => item.integrity === "invalid")) return words[lang].invalid;
    if (signatures.some((item) => item.integrity !== "intact")) return words[lang].unknown;
    if (signatures.some((item) => item.docmdp_status === "rejected")) {
      return words[lang].docmdpRejected;
    }
    if (
      signatures.some(
        (item) =>
          item.changes_since_signature !== "none_detected" || item.coverage !== "entire_file",
      )
    ) {
      return words[lang].changed;
    }
    return words[lang].intact;
  }

  function renderReport(report) {
    if (
      !report ||
      !Array.isArray(report.signatures) ||
      !Number.isSafeInteger(report.signature_count) ||
      report.signature_count !== report.signatures.length ||
      report.signature_count > 100
    ) {
      throw new Error(words[lang].genericError);
    }
    currentReport = report;
    signatureList.replaceChildren();
    report.signatures.forEach((signature, index) => {
      const item = document.createElement("li");
      const heading = document.createElement("h3");
      heading.textContent = signature.field_name || `Signature ${index + 1}`;
      item.append(heading);
      if (signature.signer) appendDetail(item, words[lang].signer, signature.signer);
      appendDetail(
        item,
        words[lang].certificateValidity,
        words[lang].values[signature.certificate_validity] || words[lang].values.not_evaluated,
      );
      appendDetail(
        item,
        words[lang].integrity,
        words[lang].values[signature.integrity] || words[lang].values.unknown,
      );
      appendDetail(
        item,
        words[lang].coverage,
        words[lang].values[signature.coverage] || words[lang].values.unknown,
      );
      appendDetail(
        item,
        words[lang].changes,
        words[lang].values[signature.changes_since_signature] || words[lang].values.unknown,
      );
      appendDetail(
        item,
        words[lang].docmdp,
        words[lang].values[signature.docmdp_status] || words[lang].values.unknown,
      );
      appendDetail(
        item,
        words[lang].trust,
        words[lang].values[signature.trust] || words[lang].values.not_evaluated,
      );
      signatureList.append(item);
    });
    summaryElement.textContent = summarizeReport(report);
    reportSection.hidden = false;
  }

  async function submitJob(body) {
    const response = await fetch("/api/jobs", { method: "POST", body });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(apiErrorMessage(result.error));
    return result;
  }

  async function pollJob(statusUrl) {
    for (let attempt = 0; attempt < 1800; attempt += 1) {
      await new Promise((resolve) => setTimeout(resolve, 900));
      const response = await fetch(statusUrl, { cache: "no-store" });
      const state = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(apiErrorMessage(state.error));
      if (state.state === "failed") throw new Error(state.error?.message || words[lang].genericError);
      if (state.state === "succeeded") return state;
      message.textContent = state.state === "queued" ? words[lang].queued : words[lang].working;
    }
    throw new Error(words[lang].genericError);
  }

  file.addEventListener("change", () => {
    document.querySelector("#filename").textContent = file.files[0]?.name || "";
    message.textContent = "";
    clearReport();
    canSubmit();
  });
  certificate?.addEventListener("change", () => {
    document.querySelector("#certificate-name").textContent = certificate.files[0]?.name || "";
    if (password) password.value = "";
    message.textContent = "";
    clearReport();
    canSubmit();
  });

  language.addEventListener("change", () => {
    lang = language.value;
    localStorage.setItem("i-love-open-converter-language", lang);
    translate();
    if (currentReport) renderReport(currentReport);
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!file.files.length || (mode === "sign" && !certificate.files.length) || submit.disabled) {
      message.textContent = words[lang].selectFile;
      return;
    }
    const body = new FormData();
    body.append("files", file.files[0]);
    if (mode === "sign") {
      body.append("files", certificate.files[0]);
      body.append("password", password.value);
    }
    body.append("operation", mode === "sign" ? "pdf.sign_certificate" : "pdf.verify_signature");
    body.append("options", JSON.stringify({ language: lang }));
    file.disabled = true;
    if (certificate) certificate.disabled = true;
    if (password) password.disabled = true;
    language.disabled = true;
    submit.disabled = true;
    clearReport();
    message.textContent = words[lang].working;
    try {
      const job = await submitJob(body);
      if (password) password.value = "";
      message.textContent = words[lang].queued;
      const state = await pollJob(job.status_url);
      if (!state.download_url || !state.signature_report_url) {
        throw new Error(words[lang].reportError);
      }
      download.href = state.download_url;
      download.hidden = false;
      if (mode === "sign") {
        reportDownload.href = state.signature_report_url;
        reportDownload.hidden = false;
      }
      const response = await fetch(state.signature_report_url, { cache: "no-store" });
      if (!response.ok) throw new Error(words[lang].reportError);
      renderReport(await response.json());
      message.textContent = mode === "sign" ? words[lang].signingDone : words[lang].verificationDone;
    } catch (error) {
      message.textContent = error instanceof Error ? error.message : words[lang].genericError;
    } finally {
      if (password) {
        password.value = "";
        password.disabled = false;
      }
      file.disabled = false;
      if (certificate) certificate.disabled = false;
      language.disabled = false;
      canSubmit();
    }
  });

  translate();
  canSubmit();
})();
