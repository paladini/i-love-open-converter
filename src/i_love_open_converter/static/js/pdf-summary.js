const file = document.querySelector('#file');
const form = document.querySelector('#form');
const language = document.querySelector('#language');
const ocr = document.querySelector('#ocr');
const ocrLanguage = document.querySelector('#ocr-language');
const ocrLanguageControl = document.querySelector('#ocr-language-control');
const submit = document.querySelector('#submit');
const message = document.querySelector('#message');
const download = document.querySelector('#download');
const filename = document.querySelector('#filename');
let lang = localStorage.getItem('i-love-open-converter-language') === 'pt-BR' ? 'pt-BR' : 'en';
let statusKey = null;

const words = {
  'pt-BR': {
    queued: 'Na fila...',
    working: 'Gerando resumo com o modelo local...',
    done: 'Resumo pronto. Confira os detalhes no PDF original.',
    noText: 'Este PDF não tem texto selecionável. Ative o OCR ou tente novamente.',
    tooLarge: 'Este PDF excede o limite do resumo local.',
    pageLimit: 'O OCR aceita PDFs com até 20 páginas.',
    ocrFailed: 'Não foi possível reconhecer o texto neste PDF. Confira a qualidade do arquivo.',
    ocrNoText: 'O OCR não encontrou texto neste PDF. Confira o idioma e a qualidade da imagem.',
    checkingPdf: 'Verificando se o PDF tem texto selecionável...',
    ocrEnabled: 'OCR ativado. Confira o idioma do documento antes de gerar o resumo.',
    error: 'Não foi possível gerar o resumo. Confira o arquivo e tente novamente.',
  },
  en: {
    queued: 'Queued...',
    working: 'Generating a summary with the local model...',
    done: 'Summary ready. Verify details against the source PDF.',
    noText: 'This PDF has no selectable text. Enable OCR or try again.',
    tooLarge: 'This PDF exceeds the local summary limit.',
    pageLimit: 'OCR supports PDFs with up to 20 pages.',
    ocrFailed: 'Could not recognize text in this PDF. Check the file quality.',
    ocrNoText: 'OCR found no text in this PDF. Check the document language and image quality.',
    checkingPdf: 'Checking the PDF for selectable text...',
    ocrEnabled: 'OCR enabled. Check the document language before creating the summary.',
    error: 'Could not create the summary. Check the file and try again.',
  },
};

function setStatus(key) {
  statusKey = key;
  message.textContent = key ? words[lang][key] : '';
}

function translate() {
  language.value = lang;
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-pt][data-en]').forEach((element) => {
    element.textContent = lang === 'en' ? element.dataset.en : element.dataset.pt;
  });
  setStatus(statusKey);
}

language.addEventListener('change', () => {
  lang = language.value;
  localStorage.setItem('i-love-open-converter-language', lang);
  translate();
});

ocr.addEventListener('change', () => {
  ocrLanguageControl.hidden = !ocr.checked;
});

file.addEventListener('change', () => {
  filename.textContent = file.files[0]?.name || '';
  submit.disabled = !file.files.length;
  setStatus(null);
  download.hidden = true;
  download.removeAttribute('href');
});

const ocrRecommendation = window.attachPdfOcrRecommendation({
  file,
  ocr,
  ocrLanguage,
  language,
  submit,
  setStatus,
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!file.files.length || submit.disabled) return;

  const body = new FormData();
  body.append('files', file.files[0]);
  body.append('operation', 'pdf.summary');
  body.append('options', JSON.stringify(ocr.checked
    ? { ocr: true, language: ocrLanguage.value }
    : {}));

  file.disabled = true;
  language.disabled = true;
  ocr.disabled = true;
  ocrLanguage.disabled = true;
  submit.disabled = true;
  download.hidden = true;
  download.removeAttribute('href');
  setStatus('working');

  try {
    const response = await fetch('/api/jobs', { method: 'POST', body });
    const job = await response.json();
    if (!response.ok) {
      const code = job.error?.code || job.detail?.error?.code;
      if (code === 'summary_too_large') throw new Error('tooLarge');
      if (code === 'page_limit_exceeded') throw new Error('pageLimit');
      if (code === 'ocr_failed') throw new Error('ocrFailed');
      if (code === 'ocr_no_text') throw new Error('ocrNoText');
      throw new Error('error');
    }

    setStatus('queued');
    while (true) {
      await new Promise((resolve) => setTimeout(resolve, 900));
      const statusResponse = await fetch(job.status_url);
      const state = await statusResponse.json();
      if (!statusResponse.ok || state.state === 'failed') {
        const code = state.error?.code;
        if (code === 'summary_no_text') throw new Error('noText');
        if (code === 'summary_too_large') throw new Error('tooLarge');
        if (code === 'page_limit_exceeded') throw new Error('pageLimit');
        if (code === 'ocr_failed') throw new Error('ocrFailed');
        if (code === 'ocr_no_text') throw new Error('ocrNoText');
        throw new Error('error');
      }
      if (state.state === 'queued') setStatus('queued');
      if (state.state === 'processing') setStatus('working');
      if (state.state === 'succeeded') {
        download.href = state.download_url;
        download.hidden = false;
        setStatus('done');
        break;
      }
    }
  } catch (error) {
    setStatus(words[lang][error.message] ? error.message : 'error');
  } finally {
    file.disabled = false;
    language.disabled = false;
    ocr.disabled = false;
    ocrLanguage.disabled = false;
    submit.disabled = !file.files.length;
    ocrRecommendation.refreshLimitText();
  }
});

translate();
