(() => {
  window.attachPdfOcrRecommendation = ({
    file,
    ocr,
    ocrLanguage,
    language,
    submit,
    setStatus,
    maxOcrPages = 20,
  }) => {
    const form = file.closest('form');
    const panel = document.createElement('section');
    panel.className = 'ocr-recommendation';
    panel.hidden = true;
    panel.setAttribute('aria-labelledby', 'ocr-recommendation-title');
    panel.setAttribute('aria-live', 'polite');

    const title = document.createElement('h2');
    title.id = 'ocr-recommendation-title';
    title.dataset.pt = 'Este PDF parece conter páginas digitalizadas';
    title.dataset.en = 'This PDF appears to contain scanned pages';

    const description = document.createElement('p');
    description.dataset.pt = 'Não encontramos texto selecionável. O OCR pode extrair o texto das páginas digitalizadas durante a conversão.';
    description.dataset.en = 'No selectable text was found. OCR can extract text from scanned pages during conversion.';

    const limit = document.createElement('p');
    limit.className = 'ocr-recommendation-limit';
    limit.hidden = true;

    const actions = document.createElement('div');
    actions.className = 'ocr-recommendation-actions';

    const enable = document.createElement('button');
    enable.type = 'button';
    enable.id = 'ocr-recommendation-enable';
    enable.className = 'primary-button';
    enable.dataset.pt = 'Ativar OCR';
    enable.dataset.en = 'Enable OCR';

    const continueWithoutOcr = document.createElement('button');
    continueWithoutOcr.type = 'button';
    continueWithoutOcr.id = 'ocr-recommendation-continue';
    continueWithoutOcr.className = 'secondary-button';
    continueWithoutOcr.dataset.pt = 'Continuar sem OCR';
    continueWithoutOcr.dataset.en = 'Continue without OCR';

    actions.append(enable, continueWithoutOcr);
    panel.append(title, description, limit, actions);
    form.insertBefore(panel, submit);

    let generation = 0;
    let requestController = null;
    let detectedPageCount = null;

    function refreshLimitText() {
      const count = detectedPageCount;
      if (count === null || count <= maxOcrPages) {
        limit.hidden = true;
        enable.disabled = false;
        ocr.disabled = false;
        return;
      }
      const template = language.value === 'pt-BR'
        ? 'Este PDF tem {count} páginas. O OCR aceita até {limit} páginas.'
        : 'This PDF has {count} pages. OCR supports up to {limit} pages.';
      limit.textContent = template.replace('{count}', String(count)).replace('{limit}', String(maxOcrPages));
      limit.hidden = false;
      enable.disabled = true;
      ocr.disabled = true;
      if (ocr.checked) {
        ocr.checked = false;
        ocr.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }

    function cancel(preserveDetection = false) {
      generation += 1;
      requestController?.abort();
      requestController = null;
      if (!preserveDetection) {
        detectedPageCount = null;
        ocr.disabled = false;
      }
      panel.hidden = true;
    }

    async function inspectSelectedFile() {
      cancel();
      if (!file.files.length) {
        setStatus(null);
        return;
      }

      const requestGeneration = generation;
      const controller = new AbortController();
      requestController = controller;
      setStatus('checkingPdf');

      const body = new FormData();
      body.append('files', file.files[0]);
      body.append('include_text_detection', 'true');

      try {
        const response = await fetch('/api/pdf/pages', {
          method: 'POST',
          body,
          signal: controller.signal,
        });
        const result = await response.json();
        if (!response.ok) throw new Error('inspection_failed');
        if (requestGeneration !== generation) return;

        setStatus(null);
        if (!Number.isInteger(result.page_count) || result.page_count < 1) return;

        detectedPageCount = result.page_count;
        refreshLimitText();
        if (result.has_selectable_text !== false || ocr.checked) {
          if (result.page_count > maxOcrPages && result.has_selectable_text !== false) {
            setStatus('pageLimit');
          }
          return;
        }
        panel.hidden = false;
      } catch {
        if (requestGeneration === generation) setStatus(null);
      } finally {
        if (requestGeneration === generation) requestController = null;
      }
    }

    enable.addEventListener('click', () => {
      if (enable.disabled) return;
      ocr.checked = true;
      ocr.dispatchEvent(new Event('change', { bubbles: true }));
      panel.hidden = true;
      setStatus('ocrEnabled');
      ocrLanguage.focus();
    });

    continueWithoutOcr.addEventListener('click', () => {
      if (ocr.checked) {
        ocr.checked = false;
        ocr.dispatchEvent(new Event('change', { bubbles: true }));
      }
      panel.hidden = true;
      setStatus(null);
      submit.focus();
    });

    file.addEventListener('change', inspectSelectedFile);
    form.addEventListener('submit', () => cancel(true), { capture: true });
    language.addEventListener('change', refreshLimitText);

    return { cancel, refreshLimitText };
  };
})();
