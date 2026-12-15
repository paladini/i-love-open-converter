const file = document.querySelector('#file');
const form = document.querySelector('#form');
const language = document.querySelector('#language');
const direction = document.querySelector('#direction');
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
    working: 'Traduzindo localmente...',
    done: 'Tradução pronta.',
    noText: 'Este PDF não tem texto selecionável. Ative o OCR ou tente novamente.',
    tooLarge: 'Este PDF excede os limites da tradução local.',
    pageLimit: 'O OCR aceita PDFs com até 20 páginas.',
    ocrFailed: 'Não foi possível reconhecer o texto neste PDF. Confira a qualidade do arquivo.',
    ocrNoText: 'O OCR não encontrou texto neste PDF. Confira o idioma e a qualidade da imagem.',
    overflow: 'O texto traduzido não cabe na página com tamanho legível.',
    unavailable: 'Os modelos locais de tradução estão indisponíveis.',
    checkingPdf: 'Verificando se o PDF tem texto selecionável...',
    ocrEnabled: 'OCR ativado. Confira o idioma do documento antes de traduzir.',
    error: 'Não foi possível traduzir o PDF. Confira o arquivo e tente novamente.',
  },
  en: {
    queued: 'Queued...',
    working: 'Translating locally...',
    done: 'Translation ready.',
    noText: 'This PDF has no selectable text. Enable OCR or try again.',
    tooLarge: 'This PDF exceeds the local translation limits.',
    pageLimit: 'OCR supports PDFs with up to 20 pages.',
    ocrFailed: 'Could not recognize text in this PDF. Check the file quality.',
    ocrNoText: 'OCR found no text in this PDF. Check the document language and image quality.',
    overflow: 'The translated text does not fit at a readable size.',
    unavailable: 'Local translation models are unavailable.',
    checkingPdf: 'Checking the PDF for selectable text...',
    ocrEnabled: 'OCR enabled. Check the document language before translating.',
    error: 'Could not translate the PDF. Check the file and try again.',
  },
};

const errors = {
  translation_no_text: 'noText',
  translation_too_large: 'tooLarge',
  translation_page_overflow: 'overflow',
  translation_unavailable: 'unavailable',
  page_limit_exceeded: 'pageLimit',
  ocr_failed: 'ocrFailed',
  ocr_no_text: 'ocrNoText',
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

  const [source, target] = direction.value.split('|');
  const options = { from: source, to: target };
  if (ocr.checked) {
    options.ocr = true;
    options.language = ocrLanguage.value;
  }
  const body = new FormData();
  body.append('files', file.files[0]);
  body.append('operation', 'pdf.translate');
  body.append('options', JSON.stringify(options));

  file.disabled = direction.disabled = language.disabled = ocr.disabled = true;
  ocrLanguage.disabled = submit.disabled = true;
  download.hidden = true;
  download.removeAttribute('href');
  setStatus('working');

  try {
    const response = await fetch('/api/jobs', { method: 'POST', body });
    const job = await response.json();
    if (!response.ok) {
      const code = job.error?.code || job.detail?.error?.code;
      throw new Error(errors[code] || 'error');
    }
    setStatus('queued');

    while (true) {
      await new Promise((resolve) => setTimeout(resolve, 900));
      const statusResponse = await fetch(job.status_url);
      const state = await statusResponse.json();
      if (!statusResponse.ok || state.state === 'failed') {
        throw new Error(errors[state.error?.code] || 'error');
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
    file.disabled = direction.disabled = language.disabled = ocr.disabled = false;
    ocrLanguage.disabled = false;
    submit.disabled = !file.files.length;
    ocrRecommendation.refreshLimitText();
  }
});

translate();
