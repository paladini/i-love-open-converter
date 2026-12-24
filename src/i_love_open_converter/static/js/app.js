const capabilityData = (() => {
  const rawEnabled = document.body?.dataset.enabledOperations;
  if (rawEnabled === undefined) return null;
  let routes = [];
  try {
    routes = JSON.parse(document.body.dataset.capabilityRoutes || "[]");
  } catch {
    routes = [];
  }
  return {
    enabled: new Set(rawEnabled.split(",").filter(Boolean)),
    routes,
  };
})();

if (capabilityData) {
  document.querySelectorAll("[data-tool]").forEach((card) => {
    if (!capabilityData.enabled.has(card.dataset.tool)) card.remove();
  });

  const routePattern = (path) => {
    const escaped = path.split(/(\{[^/]+\})/g).map((part) => {
      if (part.startsWith("{") && part.endsWith("}")) return "[^/]+";
      return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    });
    return new RegExp(`^${escaped.join("")}$`);
  };
  const routes = capabilityData.routes.map((route) => ({
    operations: route.operations,
    pattern: routePattern(route.path),
  }));
  document.querySelectorAll('a[href^="/tools/"]').forEach((card) => {
    const path = new URL(card.href, window.location.origin).pathname;
    const route = routes.find((entry) => entry.pattern.test(path));
    if (route && !route.operations.some((operation) => capabilityData.enabled.has(operation))) {
      card.remove();
    }
  });

  document.querySelectorAll(".tool-group").forEach((group) => {
    if (!group.querySelector(".tool-card")) group.hidden = true;
  });
  document.querySelectorAll('[data-domain-link="pdf"]').forEach((link) => {
    const group = document.querySelector("#pdf-tools-heading")?.closest(".tool-group");
    if (!group?.querySelector(".tool-card")) link.hidden = true;
  });
  document.querySelectorAll('[data-domain-link="image"]').forEach((link) => {
    const group = document.querySelector("#image-tools-heading")?.closest(".tool-group");
    if (!group?.querySelector(".tool-card")) link.hidden = true;
  });
}

const messages = {
  "pt-BR": {
    localBadge: "100% local", languageLabel: "Idioma", brandHome: "I Love Open Converter — início", quickNavLabel: "Atalhos de ferramentas",
    searchToolsLabel: "Buscar ferramenta", searchToolsPlaceholder: "Buscar ferramenta…", removeSingleFile: "Remover {name}",
    removeFile: "Remover arquivos", addMoreFiles: "+ Adicionar", moveUp: "Mover para cima", moveDown: "Mover para baixo", privacyLabel: "Privacidade e software livre", heroEyebrow: "SEUS ARQUIVOS, SUAS REGRAS",
    heroTitle: 'Ferramentas online para PDFs e imagens.<br><span>Gratuitas e no seu servidor.</span>',
    heroDescription: "Ferramentas práticas para seus arquivos, executadas no seu próprio servidor. Sem anúncios. Sem enviar seus documentos para a nuvem.",
    metaOpen: "Open-source", metaPrivate: "Arquivos permanecem locais", metaFree: "Gratuito para self-host",
    toolsEyebrow: "A CAIXA DE FERRAMENTAS", toolsTitle: "O que vamos transformar?", toolsNote: "Escolha uma ferramenta para começar",
    categoryLabel: "Categorias de ferramentas", categoryAll: "Todas", categoryOrganize: "Organizar PDF", categoryOptimize: "Otimizar PDF", categoryConvert: "Converter PDF", categoryEdit: "Editar PDF", categorySecurity: "Segurança PDF", categoryIntelligence: "PDF Intelligence", categoryComingSoon: "Esta categoria será incluída em uma próxima etapa.",
    categoryWorkflows: "Fluxos de trabalho", imageOptimize: "Otimizar", imageCreate: "Criar", imageEdit: "Editar", imageConvert: "Converter", imageSecurity: "Segurança", comingSoon: "Em breve",
    imageGroup: "Imagens", imageCount: "18 disponíveis", pdfGroup: "PDF", pdfCount: "33 ferramentas", convertCardTitle: "Converter para JPG",
    fromSvgTitle: "Converter de SVG", fromSvgHint: "PNG, JPG ou WebP até 40 MP", fromSvgNote: "Conversão local de SVG estático. Scripts, animações e recursos externos são recusados.", svgFileTypes: "SVG estático · até 10 MiB", svgUnavailable: "A conversão de SVG exige um worker Linux isolado.",
    fromPsdTitle: "Converter de PSD", fromPsdHint: "PNG, JPG ou WebP até 40 MP", fromPsdNote: "O PSD é achatado localmente em uma imagem. Documentos com objetos inteligentes não são aceitos.", psdFileTypes: "PSD · RGB ou escala de cinza, 8 bits · até {maxFileMb} MB · 40 MP", psdUnavailable: "A conversão de PSD exige um worker Linux isolado.",
    fromHeicTitle: "Converter de HEIC", fromHeicHint: "JPG local · até 40 MP e 32.768 px por lado", fromHeicNote: "Conversão HEIC/HEIF local para JPG. Cada arquivo deve conter uma imagem estática de até 40 MP e 32.768 px por lado.", heicFileTypes: "HEIC, HEIF ou HIF · até {maxFileMb} MB · 40 MP · 32.768 px por lado", heicUnavailable: "A conversão de HEIC exige um worker Linux isolado com o decodificador local.", heicTooLarge: "A imagem HEIC/HEIF excede o limite de 40 MP ou a dimensão máxima.",
    fromRawTitle: "Converter de RAW", fromRawHint: "JPG local · até 40 MP e 32.768 px por lado", fromRawNote: "Conversão local de RAW para JPG. O suporte depende do modelo da câmera; imagens acima de 40 MP ou 32.768 px por lado são recusadas.", rawFileTypes: "RAW de câmera · limite de 100 MiB por arquivo · formatos: .3fr, .ari, .arw, .bay, .cap, .cr2, .cr3, .crw, .dcr, .dcs, .dng, .drf, .eip, .erf, .fff, .gpr, .iiq, .k25, .kdc, .mdc, .mef, .mos, .mrw, .nef, .nrw, .orf, .pef, .ptx, .raf, .raw, .rw2, .rwl, .sr2, .srf, .srw", rawUnavailable: "A conversão RAW exige um worker Linux isolado com o decodificador local.", rawTooLarge: "A imagem RAW excede o limite de 40 MP ou a dimensão máxima.",
    convertTitle: "Converter imagem", convertHint: "JPEG, PNG, GIF estático ou WebP", fromJpgTitle: "Converter de JPG", fromJpgHint: "Crie PNGs ou um GIF animado", resizeTitle: "Redimensionar imagem",
    firstUseTitle: "Comece em três passos", firstUseChoose: "Escolha uma ferramenta para o seu arquivo.", firstUseAdd: "Adicione o arquivo que quer transformar.", firstUseDownload: "Acompanhe o processamento e baixe o resultado.",
    resizeHint: "Defina largura e altura", compressImageTitle: "Comprimir imagem", compressHint: "Controle a qualidade final",
    rotateImageTitle: "Girar imagem", rotateHint: "90°, 180° ou 270°", editorTitle: "Editor de fotos", editorHint: "Texto, efeitos, molduras e stickers",
    editorTextLabel: "Texto", editorTextPlaceholder: "Digite uma legenda (opcional)", editorTextSize: "Tamanho do texto", editorPosition: "Posição",
    editorTextColor: "Cor do texto", editorOpacity: "Opacidade do texto (%)", editorFilter: "Efeito", editorFrame: "Moldura",
    editorFrameWidth: "Espessura da moldura (%)", editorFrameColor: "Cor da moldura", editorSticker: "Sticker vetorial",
    editorStickerPosition: "Posição do sticker", editorStickerSize: "Tamanho do sticker", editorStickerColor: "Cor do sticker",
    editorOriginal: "Original", editorGrayscale: "Preto e branco", editorSepia: "Sépia", editorInvert: "Inverter cores",
    editorNoFrame: "Sem moldura", editorSolidFrame: "Moldura simples", editorDoubleFrame: "Moldura dupla", editorNoSticker: "Sem sticker",
    editorHeart: "Coração", editorStar: "Estrela", editorSun: "Sol", editorCheck: "Marca de seleção", editorArrow: "Seta", editorSpeech: "Balão de fala",
    editorSmall: "Pequeno", editorMedium: "Médio", editorLarge: "Grande", editorTopLeft: "Superior esquerda", editorTopCenter: "Superior central",
    editorTopRight: "Superior direita", editorCenterLeft: "Centro esquerda", editorCenter: "Centro", editorCenterRight: "Centro direita",
    editorBottomLeft: "Inferior esquerda", editorBottomCenter: "Inferior central", editorBottomRight: "Inferior direita", editorOneImage: "O editor aceita uma imagem por vez.",
    mergeTitle: "Mesclar PDF",
    splitTitle: "Dividir PDF", splitHint: "Escolha intervalos de páginas", rotatePdfTitle: "Girar PDF", rotatePdfHint: "Gire todas as páginas",
    compressPdfTitle: "Comprimir PDF", compressPdfHint: "Otimização local sem perdas", pdfCompressionProfileLabel: "Perfil de compressão", profileLossless: "Sem perdas", profileRecommended: "Recomendado", profileExtreme: "Extremo", mergeHint: "Una arquivos na ordem desejada",
    pdfToImageTitle: "PDF para JPG", pdfToImageHint: "Uma imagem por página", imageToPdfTitle: "JPG para PDF",
    imageToPdfHint: "Uma página para cada imagem", cropImageTitle: "Recortar imagem", cropImageHint: "Defina uma área em pixels", cropVisualLabel: "Área de recorte visual", cropVisualInstructions: "Arraste a caixa ou as alças para ajustar a área de recorte.", cropAspectLabel: "Proporção", cropAspectFree: "Livre", cropLeftLabel: "Esquerda (px)", cropTopLabel: "Topo (px)", cropWidthLabel: "Largura do recorte (px)", cropHeightLabel: "Altura do recorte (px)", cropOutOfBounds: "O recorte precisa caber dentro de cada imagem.", watermarkImageTitle: "Marcar imagem", watermarkImageHint: "Texto ou imagem sobre suas fotos", watermarkModeLabel: "Tipo de marca d'água", watermarkTextMode: "Texto", watermarkOverlayMode: "Imagem", watermarkTextLabel: "Texto da marca d'água", watermarkFileLabel: "Imagem da marca d'água (PNG, JPG ou WebP)", watermarkPositionLabel: "Posição", watermarkOpacityLabel: "Transparência (%)", positionTopLeft: "Superior esquerda", positionTopCenter: "Superior central", positionTopRight: "Superior direita", positionCenterLeft: "Centro esquerda", positionCenter: "Centro", positionCenterRight: "Centro direita", positionBottomLeft: "Inferior esquerda", positionBottomCenter: "Inferior central", positionBottomRight: "Inferior direita", watermarkTitle: "Marca d’água", watermarkHint: "Texto ou imagem em cada página", pageNumbersTitle: "Números de página", pageNumbersHint: "Adicione números de página", rangesLabel: "Intervalos (ex.: 1-3,5)", memeTitle: "Criar meme", memeHint: "Adicione legendas à sua imagem", memeTopLabel: "Texto superior", memeBottomLabel: "Texto inferior", memeTextPlaceholder: "Digite sua legenda (até 300 caracteres)", memeButton: "Criar meme", upscaleTitle: "Melhorar imagem", upscaleHint: "Ampliação local em 2× ou 4×; saída de até 40 MP, sem IA.", upscaleScaleLabel: "Escala", upscaleLimit: "Usamos interpolação Lanczos e nitidez leve. A ampliação não cria detalhes que não existem no original.", upscaleDimensions: "Saída estimada: {width} × {height} px ({megapixels} MP).", removeBackgroundTitle: "Remover fundo", removeBackgroundHint: "Remoção local com IA; PNG transparente até 40 MP.", removeBackgroundNote: "O modelo funciona localmente. O resultado depende da imagem e pode não remover todas as bordas com perfeição.", blurFacesTitle: "Desfocar cara", blurFacesHint: "Desfoque frontal e de perfil local; até 40 MP.", blurFacesNote: "A detecção pode não encontrar todos os rostos. Revise a imagem antes de compartilhar.", noFacesDetected: "Nenhum rosto foi detectado. Revise a imagem e tente novamente.", blurPlatesTitle: "Desfocar placas", blurPlatesHint: "Detecção local até 40 MP; selecione uma imagem.", blurPlatesNote: "A detecção automática pode não encontrar todas as placas. Revise a imagem antes de compartilhar.", noPlatesDetected: "Nenhuma placa foi detectada. Confira a imagem ou selecione as regiões manualmente.", blurRegionsTitle: "Desfocar objetos", blurRegionsHint: "Marque regiões manualmente em uma imagem de até 40 MP.", blurRegionsNote: "Marque as áreas que deseja ocultar na prévia. Apenas as regiões selecionadas serão desfocadas.", blurRegionsLabel: "Seleção de regiões", blurRegionsPreviewLabel: "Prévia da imagem para seleção de regiões", blurRegionsInstructions: "Arraste sobre a imagem para marcar uma região. O máximo é 20 regiões.", blurRegionsClear: "Limpar regiões", blurRegionsSelected: "Regiões selecionadas: {count}/20", blurRegionRemove: "Remover região {index}", blurRegionTooSmall: "A região precisa ter pelo menos 4 pixels de largura e altura.", blurRegionLimit: "Você pode marcar até 20 regiões.", blurRegionRequired: "Marque pelo menos uma região na imagem.", previewFailed: "Não foi possível abrir a prévia desta imagem.",
    imageDropTitle: "Solte suas imagens aqui", pdfDropTitle: "Solte seus PDFs aqui",
    pdfConvertButton: "Processar PDF", imageToPdfButton: "Criar PDF",
    imagePdfPageSizeLabel: "Tamanho da página", imagePdfPageA4: "A4", imagePdfPageLetter: "Carta (Letter)", imagePdfPageImage: "Tamanho da imagem",
    imagePdfOrientationLabel: "Orientação", imagePdfOrientationAuto: "Automática", imagePdfOrientationPortrait: "Retrato", imagePdfOrientationLandscape: "Paisagem",
    imagePdfMarginLabel: "Margens", imagePdfMarginStandard: "Padrão (28,35 pt)", imagePdfMarginNone: "Sem margens", imagePdfFitNote: "A imagem inteira será ajustada sem cortes; uma orientação diferente pode deixar espaço em branco.",
    comingSoon: "Em breve", soon: "Em breve", selectedTool: "FERRAMENTA SELECIONADA",
    widthLabel: "Largura (px)", heightLabel: "Altura (px)",
    resizeModeLabel: "Modo de redimensionamento", resizeByPixels: "Por pixels", resizeByPercent: "Por porcentagem",
    resizePercentLabel: "Escala (%)", resizePresetsLabel: "Atalhos", resizeLockRatio: "Manter proporção",
    resizePresetSquare: "1:1 (1080×1080)", resizePresetThumb: "Miniatura (480px)",
    resizeDimensions: "Saída estimada: {width} × {height} px ({megapixels} MP).",
    resizePercentBatch: "Cada imagem será redimensionada para {percent}% do tamanho original.",
    resizeTooLarge: "A saída estimada passa do limite de 40 MP. Reduza as dimensões ou a porcentagem.",
    qualityLabel: "Qualidade", degreesLabel: "Rotação",
    dropTitle: "Solte sua imagem aqui", dropOr: "ou", browse: "escolha um arquivo",
    fileTypes: "JPG, PNG, GIF estático, WEBP, BMP, TIFF · até {maxFileMb} MB", jpgFileTypes: "JPG · até {maxFileMb} MB", outputLabel: "Converter para",
    pdfFileTypes: "PDF · até {maxFileMb} MB",
    resultFormat: "Formato de saída", localNote: "Seu arquivo é processado no servidor que você controla.",
    convertButton: "Converter imagem", downloadButton: "Baixar arquivo", startAgain: "Converter outro arquivo",
    trustLocalTitle: "Hospedado por você", trustLocalBody: "Seus arquivos ficam no seu HomeLab",
    trustNoAdsTitle: "Sem anúncios ou rastreadores", trustNoAdsBody: "Sem conexões com serviços externos",
    trustOpenTitle: "Feito para ser aberto", trustOpenBody: "Código aberto, gratuito e seu",
    footerText: "Seu espaço. Seus arquivos. Sem complicação.",
    queued: "Na fila. Vamos começar assim que o worker estiver disponível.",
    processing: "Processando seus arquivos...", succeeded: "Seus arquivos estão prontos.",
    selectFile: "Escolha uma imagem antes de converter.", uploadError: "Não foi possível enviar o arquivo. Tente novamente.",
    invalidFile: "O arquivo não é válido ou está protegido por senha.", unsupportedFormat: "Formato não suportado. Use os formatos indicados pela ferramenta.",
    sizeComparison: "Original: {before} · Resultado: {after}",
    summarySaved: "{percent}% menor", summarySavedTiny: "Menos de 1% menor", summaryNoGain: "Sem redução de tamanho",
    summaryNoGainHint: "Este arquivo já estava otimizado. Se preferir, mantenha o original.",
    summaryDetail: "{before} → {after} (economia de {saved})",
    compareLabel: "Comparar antes e depois", compareBeforeTag: "Antes", compareAfterTag: "Depois",
    compareCaption: "{bw} × {bh} px · {bs} → {aw} × {ah} px · {as}",
    fileTooLarge: "O arquivo excede o limite configurado.", requestTooLarge: "O envio excede o limite total.",
    processingFailed: "Não foi possível processar este arquivo.", genericError: "Algo deu errado. Tente novamente.",
    tooManyFiles: "A quantidade de arquivos excede o limite.", invalidOptions: "As opções selecionadas não são válidas.",
    conversionFailed: "A conversão falhou. Verifique o arquivo e tente novamente.",
    pdfPasswordLabel: "Senha do PDF (se protegido)", pdfPasswordRequired: "Informe a senha do PDF e tente novamente.",
    pdfPasswordInvalid: "A senha informada não foi aceita. Confira e tente novamente.",
    credentialHandoffExpired: "As senhas temporárias expiraram. Envie os arquivos novamente para continuar.",
    splitModeLabel: "Saída das páginas selecionadas",
    splitModeRanges: "Separar por intervalos (comportamento atual)",
    splitModeExtract: "Um PDF com as páginas selecionadas",
    splitModePages: "Um PDF por página selecionada (ZIP; até 1.000 páginas)",
    splitOrderHint: "Intervalos seguem a ordem informada; as opções de extração seguem a ordem original do PDF.",
    splitPageLimitExceeded: "A extração em PDFs separados aceita até 1.000 páginas selecionadas. Divida a seleção em grupos menores.",
    splitEmptySelection: "Selecione páginas ou informe intervalos para continuar; use Selecionar todas quando a prévia estiver disponível.",
  },
  en: {
    localBadge: "100% local", languageLabel: "Language", brandHome: "I Love Open Converter — home", quickNavLabel: "Tool shortcuts",
    searchToolsLabel: "Search tools", searchToolsPlaceholder: "Search tools…", removeSingleFile: "Remove {name}",
    removeFile: "Remove files", addMoreFiles: "+ Add more", moveUp: "Move up", moveDown: "Move down", privacyLabel: "Privacy and open-source software", heroEyebrow: "YOUR FILES, YOUR RULES",
    heroTitle: 'Online tools for PDF and images.<br><span>Free and on your server.</span>',
    heroDescription: "Practical tools for your files, running on your own server. No ads. No sending documents to the cloud.",
    metaOpen: "Open source", metaPrivate: "Files stay on your server", metaFree: "Free to self-host",
    toolsEyebrow: "THE TOOLBOX", toolsTitle: "What shall we transform?", toolsNote: "Choose a tool to get started",
    categoryLabel: "Tool categories", categoryAll: "All", categoryOrganize: "Organize PDF", categoryOptimize: "Optimize PDF", categoryConvert: "Convert PDF", categoryEdit: "Edit PDF", categorySecurity: "PDF security", categoryIntelligence: "PDF Intelligence", categoryComingSoon: "This category will be included in a future stage.",
    categoryWorkflows: "Workflows", imageOptimize: "Optimize", imageCreate: "Create", imageEdit: "Edit", imageConvert: "Convert", imageSecurity: "Security", comingSoon: "Coming soon",
    imageGroup: "Images", imageCount: "18 available", pdfGroup: "PDF", pdfCount: "33 tools", convertCardTitle: "Convert to JPG",
    fromSvgTitle: "Convert from SVG", fromSvgHint: "PNG, JPG, or WebP up to 40 MP", fromSvgNote: "Local static SVG conversion. Scripts, animations, and external resources are rejected.", svgFileTypes: "Static SVG · up to 10 MiB", svgUnavailable: "SVG conversion requires an isolated Linux worker.",
    fromPsdTitle: "Convert from PSD", fromPsdHint: "PNG, JPG, or WebP up to 40 MP", fromPsdNote: "PSD files are flattened into one image locally. Documents with smart objects are not supported.", psdFileTypes: "PSD · RGB or grayscale, 8-bit · up to {maxFileMb} MB · 40 MP", psdUnavailable: "PSD conversion requires an isolated Linux worker.",
    fromHeicTitle: "Convert from HEIC", fromHeicHint: "Local JPG · up to 40 MP and 32,768 px on either side", fromHeicNote: "Local HEIC/HEIF to JPG conversion. Each file must contain one static image up to 40 MP and 32,768 px on either side.", heicFileTypes: "HEIC, HEIF, or HIF · up to {maxFileMb} MB · 40 MP · 32,768 px on either side", heicUnavailable: "HEIC conversion requires an isolated Linux worker with the local decoder.", heicTooLarge: "The HEIC/HEIF image is over the 40 MP or maximum dimension limit.",
    fromRawTitle: "Convert from RAW", fromRawHint: "Local JPG · up to 40 MP and 32,768 px on either side", fromRawNote: "Local RAW to JPG conversion. Support depends on the camera model; images over 40 MP or 32,768 px on either side are rejected.", rawFileTypes: "Camera RAW · 100 MiB per file · formats: .3fr, .ari, .arw, .bay, .cap, .cr2, .cr3, .crw, .dcr, .dcs, .dng, .drf, .eip, .erf, .fff, .gpr, .iiq, .k25, .kdc, .mdc, .mef, .mos, .mrw, .nef, .nrw, .orf, .pef, .ptx, .raf, .raw, .rw2, .rwl, .sr2, .srf, .srw", rawUnavailable: "RAW conversion requires an isolated Linux worker with the local decoder.", rawTooLarge: "The RAW image is over the 40 MP or maximum dimension limit.",
    convertTitle: "Convert image", convertHint: "JPEG, PNG, static GIF, or WebP", fromJpgTitle: "Convert from JPG", fromJpgHint: "Create PNG files or an animated GIF", resizeTitle: "Resize image",
    firstUseTitle: "Get started in three steps", firstUseChoose: "Choose a tool for your file.", firstUseAdd: "Add the file you want to transform.", firstUseDownload: "Follow the job and download the result.",
    resizeHint: "Set width and height", compressImageTitle: "Compress image", compressHint: "Control output quality",
    rotateImageTitle: "Rotate image", rotateHint: "90°, 180°, or 270°", editorTitle: "Photo editor", editorHint: "Text, effects, frames, and stickers",
    editorTextLabel: "Text", editorTextPlaceholder: "Enter a caption (optional)", editorTextSize: "Text size", editorPosition: "Position",
    editorTextColor: "Text color", editorOpacity: "Text opacity (%)", editorFilter: "Effect", editorFrame: "Frame",
    editorFrameWidth: "Frame width (%)", editorFrameColor: "Frame color", editorSticker: "Vector sticker",
    editorStickerPosition: "Sticker position", editorStickerSize: "Sticker size", editorStickerColor: "Sticker color",
    editorOriginal: "Original", editorGrayscale: "Grayscale", editorSepia: "Sepia", editorInvert: "Invert colors",
    editorNoFrame: "No frame", editorSolidFrame: "Solid frame", editorDoubleFrame: "Double frame", editorNoSticker: "No sticker",
    editorHeart: "Heart", editorStar: "Star", editorSun: "Sun", editorCheck: "Check mark", editorArrow: "Arrow", editorSpeech: "Speech bubble",
    editorSmall: "Small", editorMedium: "Medium", editorLarge: "Large", editorTopLeft: "Top left", editorTopCenter: "Top center",
    editorTopRight: "Top right", editorCenterLeft: "Center left", editorCenter: "Center", editorCenterRight: "Center right",
    editorBottomLeft: "Bottom left", editorBottomCenter: "Bottom center", editorBottomRight: "Bottom right", editorOneImage: "The editor accepts one image at a time.",
    mergeTitle: "Merge PDF",
    splitTitle: "Split PDF", splitHint: "Choose page ranges", rotatePdfTitle: "Rotate PDF", rotatePdfHint: "Rotate every page",
    compressPdfTitle: "Compress PDF", compressPdfHint: "Local lossless optimization", pdfCompressionProfileLabel: "Compression profile", profileLossless: "Lossless", profileRecommended: "Recommended", profileExtreme: "Extreme", mergeHint: "Join files in the order shown",
    pdfToImageTitle: "PDF to JPG", pdfToImageHint: "One image per page", imageToPdfTitle: "JPG to PDF",
    imageToPdfHint: "One page for each image", cropImageTitle: "Crop image", cropImageHint: "Set an area in pixels", cropVisualLabel: "Visual crop area", cropVisualInstructions: "Drag the box or handles to adjust the crop area.", cropAspectLabel: "Aspect ratio", cropAspectFree: "Free", cropLeftLabel: "Left (px)", cropTopLabel: "Top (px)", cropWidthLabel: "Crop width (px)", cropHeightLabel: "Crop height (px)", cropOutOfBounds: "The crop must fit within every image.", watermarkImageTitle: "Watermark image", watermarkImageHint: "Add text or a logo to your photos", watermarkModeLabel: "Watermark type", watermarkTextMode: "Text", watermarkOverlayMode: "Image", watermarkTextLabel: "Watermark text", watermarkFileLabel: "Watermark image (PNG, JPG, or WebP)", watermarkPositionLabel: "Position", watermarkOpacityLabel: "Opacity (%)", positionTopLeft: "Top left", positionTopCenter: "Top center", positionTopRight: "Top right", positionCenterLeft: "Center left", positionCenter: "Center", positionCenterRight: "Center right", positionBottomLeft: "Bottom left", positionBottomCenter: "Bottom center", positionBottomRight: "Bottom right", watermarkTitle: "Watermark", watermarkHint: "Text or image on every page", pageNumbersTitle: "Page numbers", pageNumbersHint: "Add page numbers", rangesLabel: "Page ranges (e.g. 1-3,5)", memeTitle: "Create meme", memeHint: "Add captions to your image", memeTopLabel: "Top text", memeBottomLabel: "Bottom text", memeTextPlaceholder: "Enter a caption (up to 300 characters)", memeButton: "Create meme", upscaleTitle: "Upscale image", upscaleHint: "Local 2× or 4× resize; output up to 40 MP, no AI.", upscaleScaleLabel: "Scale", upscaleLimit: "Uses Lanczos resampling and light sharpening. Upscaling cannot create details missing from the original.", upscaleDimensions: "Estimated output: {width} × {height} px ({megapixels} MP).",
    removeBackgroundTitle: "Remove background", removeBackgroundHint: "Local AI removal; transparent PNG up to 40 MP.", removeBackgroundNote: "The model runs locally. Results depend on the image and may not remove every edge perfectly.",
    blurFacesTitle: "Blur faces", blurFacesHint: "Blur frontal and profile faces locally; up to 40 MP.", blurFacesNote: "Detection may miss faces. Review the image before sharing.", noFacesDetected: "No faces were detected. Review the image and try again.", blurPlatesTitle: "Blur license plates", blurPlatesHint: "Local detection up to 40 MP; choose one image.", blurPlatesNote: "Automatic detection may miss plates. Review the image before sharing.", noPlatesDetected: "No plate was detected. Check the image or select regions manually.", blurRegionsTitle: "Blur objects", blurRegionsHint: "Mark regions manually on one image up to 40 MP.", blurRegionsNote: "Mark the areas you want to hide on the preview. Only selected regions are blurred.", blurRegionsLabel: "Region selection", blurRegionsPreviewLabel: "Image preview for region selection", blurRegionsInstructions: "Drag over the image to mark a region. You can mark up to 20 regions.", blurRegionsClear: "Clear regions", blurRegionsSelected: "Selected regions: {count}/20", blurRegionRemove: "Remove region {index}", blurRegionTooSmall: "A region must be at least 4 pixels wide and high.", blurRegionLimit: "You can mark up to 20 regions.", blurRegionRequired: "Mark at least one region on the image.", previewFailed: "This image preview could not be opened.",
    imageDropTitle: "Drop your images here", pdfDropTitle: "Drop your PDFs here",
    pdfConvertButton: "Process PDF", imageToPdfButton: "Create PDF",
    imagePdfPageSizeLabel: "Page size", imagePdfPageA4: "A4", imagePdfPageLetter: "Letter", imagePdfPageImage: "Image dimensions",
    imagePdfOrientationLabel: "Orientation", imagePdfOrientationAuto: "Automatic", imagePdfOrientationPortrait: "Portrait", imagePdfOrientationLandscape: "Landscape",
    imagePdfMarginLabel: "Margins", imagePdfMarginStandard: "Standard (28.35 pt)", imagePdfMarginNone: "None", imagePdfFitNote: "The full image fits without cropping; a different page orientation may leave whitespace.",
    comingSoon: "Coming soon", soon: "Soon", selectedTool: "SELECTED TOOL",
    widthLabel: "Width (px)", heightLabel: "Height (px)",
    resizeModeLabel: "Resize mode", resizeByPixels: "By pixels", resizeByPercent: "By percentage",
    resizePercentLabel: "Scale (%)", resizePresetsLabel: "Presets", resizeLockRatio: "Lock aspect ratio",
    resizePresetSquare: "1:1 (1080×1080)", resizePresetThumb: "Thumbnail (480px)",
    resizeDimensions: "Estimated output: {width} × {height} px ({megapixels} MP).",
    resizePercentBatch: "Each image will be scaled to {percent}% of its original size.",
    resizeTooLarge: "Estimated output exceeds the 40 MP limit. Reduce dimensions or percentage.",
    qualityLabel: "Quality", degreesLabel: "Rotation",
    dropTitle: "Drop your image here", dropOr: "or", browse: "choose a file",
    fileTypes: "JPG, PNG, static GIF, WEBP, BMP, TIFF · up to {maxFileMb} MB", jpgFileTypes: "JPG · up to {maxFileMb} MB", outputLabel: "Convert to",
    pdfFileTypes: "PDF · up to {maxFileMb} MB",
    resultFormat: "Output format", localNote: "Your file is processed on the server you control.",
    convertButton: "Convert image", downloadButton: "Download file", startAgain: "Convert another file",
    trustLocalTitle: "Hosted by you", trustLocalBody: "Your files stay on your HomeLab",
    trustNoAdsTitle: "No ads or trackers", trustNoAdsBody: "No external service connections",
    trustOpenTitle: "Made to stay open", trustOpenBody: "Open source, free, and yours",
    footerText: "Your space. Your files. No fuss.",
    queued: "Queued. We’ll start as soon as the worker is available.",
    processing: "Processing your files...", succeeded: "Your files are ready.",
    selectFile: "Choose an image before converting.", uploadError: "The file could not be uploaded. Try again.",
    invalidFile: "This file is invalid or protected by a password.", unsupportedFormat: "Unsupported format. Use a format listed for this tool.",
    sizeComparison: "Original: {before} · Result: {after}",
    summarySaved: "{percent}% smaller", summarySavedTiny: "Less than 1% smaller", summaryNoGain: "No size reduction",
    summaryNoGainHint: "This file was already optimized. You may prefer to keep the original.",
    summaryDetail: "{before} → {after} ({saved} saved)",
    compareLabel: "Compare before and after", compareBeforeTag: "Before", compareAfterTag: "After",
    compareCaption: "{bw} × {bh} px · {bs} → {aw} × {ah} px · {as}",
    fileTooLarge: "The file is over the configured size limit.", requestTooLarge: "The upload is over the total size limit.",
    processingFailed: "This file could not be processed.", genericError: "Something went wrong. Try again.",
    tooManyFiles: "The number of files is over the limit.", invalidOptions: "The selected options are not valid.",
    conversionFailed: "Conversion failed. Check the file and try again.",
    pdfPasswordLabel: "PDF password (if protected)", pdfPasswordRequired: "Enter the PDF password and try again.",
    pdfPasswordInvalid: "The password was not accepted. Check it and try again.",
    credentialHandoffExpired: "Temporary passwords expired. Upload the files again to continue.",
    splitModeLabel: "Output for selected pages",
    splitModeRanges: "Split by ranges (current behavior)",
    splitModeExtract: "One PDF with the selected pages",
    splitModePages: "One PDF per selected page (ZIP; up to 1,000 pages)",
    splitOrderHint: "Ranges follow the order entered; extraction modes follow the original PDF order.",
    splitPageLimitExceeded: "Per-page extraction accepts up to 1,000 selected pages. Split the selection into smaller groups.",
    splitEmptySelection: "Select pages or enter ranges to continue; use Select all when previews are available.",
  },
};

if (capabilityData) {
  const groupCount = (selector) =>
    document.querySelectorAll(`${selector} .tool-card:not(.coming-soon-card)`).length;
  const imageCount = groupCount(".image-group");
  const pdfCount = groupCount(".pdf-group");
  messages["pt-BR"].imageCount = `${imageCount} disponíveis`;
  messages.en.imageCount = `${imageCount} available`;
  messages["pt-BR"].pdfCount = `${pdfCount} ferramentas`;
  messages.en.pdfCount = `${pdfCount} tools`;
}

const converterPanel = document.querySelector("#converter-panel");
const converterHeadingIcon = document.querySelector("#converter-heading-icon");
const activeDomainPill = document.querySelector("#active-domain-pill");
const catalogSearchInput = document.querySelector("[data-catalog-search]");
const form = document.querySelector("#convert-form");
const fileInput = document.querySelector("#file-input");
const selectedFile = document.querySelector("#selected-file");
const selectedName = document.querySelector("#selected-file-name");
const selectedSize = document.querySelector("#selected-file-size");
const addMoreButton = document.querySelector("#add-more-files");
const outputFormat = document.querySelector("#output-format");
const watermarkKind = document.querySelector("#watermark-kind");
const watermarkText = document.querySelector("#watermark-text");
const watermarkImage = document.querySelector("#watermark-image");
const formatRow = document.querySelector("#format-row");
const formatTarget = document.querySelector("#format-target-label");
const formatTargetIcon = document.querySelector("#format-target-icon");
const dropZone = document.querySelector("#drop-zone");
const formError = document.querySelector("#form-error");
const jobStatus = document.querySelector("#job-status");
const jobStatusText = document.querySelector("#job-status-text");
const jobSpinner = document.querySelector("#job-spinner");
const jobResult = document.querySelector("#job-result");
const resultName = document.querySelector("#result-name");
const resultSummary = document.querySelector("#result-summary");
const resultSummaryHeadline = document.querySelector("#result-summary-headline");
const resultSummaryDetail = document.querySelector("#result-summary-detail");
const compare = document.querySelector("#compare");
const compareStage = document.querySelector("#compare-stage");
const compareBefore = document.querySelector("#compare-before");
const compareAfter = document.querySelector("#compare-after");
const compareRange = document.querySelector("#compare-range");
const compareCaption = document.querySelector("#compare-caption");
const downloadButton = document.querySelector("#download-button");
const nextToolsBar = document.querySelector("#next-tools-bar");
const resetButton = document.querySelector("#reset-button");
const submitButton = document.querySelector("#submit-button");
const blurRegionEditor = document.querySelector("#blur-region-editor");
const blurRegionCanvas = document.querySelector("#blur-region-canvas");
const blurRegionCount = document.querySelector("#blur-region-count");
const blurRegionList = document.querySelector("#blur-region-list");
const imageCropEditor = document.querySelector("#image-crop-editor");
const imageCropPreview = document.querySelector("#image-crop-preview");
const cropAspectButtons = Array.from(document.querySelectorAll("[data-option='crop-aspect'] .crop-aspect-btn"));
const cropInputs = ["crop-left", "crop-top", "crop-width", "crop-height"].map((id) => document.querySelector(`#${id}`));
const pdfThumbnailPanel = document.querySelector("#pdf-thumbnail-grid");
const watermarkPreviewPanel = document.querySelector("#watermark-preview-panel");
const rangesInput = document.querySelector("#ranges");
const splitModeGroup = document.querySelector('[data-option="split-output-mode"]');
let pdfThumbGrid = null;
let pdfPageRotations = {};
let imageWatermarkPreview = null;
let watermarkBgUrl = null;
let watermarkOverlayUrl = null;
const resizeWidthInput = document.querySelector("#width");
const resizeHeightInput = document.querySelector("#height");
const resizePercentInput = document.querySelector("#resize-percent");
const resizeLockRatio = document.querySelector("#resize-lock-ratio");
const resizeDimensionsEl = document.querySelector("#resize-dimensions");
const resizeModeButtons = Array.from(document.querySelectorAll("[data-resize-mode]"));
const resizePercentPresetButtons = Array.from(document.querySelectorAll("[data-resize-percent]"));
const resizePixelPresetButtons = Array.from(document.querySelectorAll("[data-resize-width]"));
const MAX_RESIZE_OUTPUT_PIXELS = 40_000_000;
let resizeMode = "pixels";
let resizeNaturalSize = null;
let resizeSizeRequestId = 0;
let blurRegions = [];
let blurPreviewBitmap = null;
let blurPreviewRequest = 0;
let blurRegionController = null;
let imageCropper = null;
let imageCropUrl = null;
let imageCropRequest = 0;
let isSyncingImageCrop = false;
let imageCropAspectRatio = NaN;
let previewObjectUrls = [];
let appendNextSelection = false;
let activeCategory = "all";
const pdfPasswordByFile = new WeakMap();
const languageSelect = document.querySelector("#language");
let currentFiles = [];
let currentOperation = "image.convert";
let currentLanguage = localStorage.getItem("i-love-open-converter-language") === "pt-BR" ? "pt-BR" : "en";
let pollTimer = null;
let currentStatusKey = null;
let currentErrorKey = null;
let currentResultPayload = null;

function t(key) { return messages[currentLanguage][key] || messages["pt-BR"][key] || key; }

function updateDomainTheme(operation) {
  const isPdfDomain = operation.startsWith("pdf.") || operation === "image.to_pdf";
  if (converterPanel) {
    converterPanel.dataset.domain = isPdfDomain ? "pdf" : "image";
  }
  if (activeDomainPill) {
    activeDomainPill.dataset.i18n = isPdfDomain ? "pdfGroup" : "imageGroup";
    activeDomainPill.textContent = t(isPdfDomain ? "pdfGroup" : "imageGroup");
  }
  const activeCardSvg = document.querySelector(`[data-tool="${operation}"] .tool-icon svg`);
  if (converterHeadingIcon && activeCardSvg) {
    converterHeadingIcon.replaceChildren(activeCardSvg.cloneNode(true));
  }
}

function applyLanguage(language) {
  currentLanguage = language === "en" ? "en" : "pt-BR";
  document.documentElement.lang = currentLanguage;
  languageSelect.value = currentLanguage;
  localStorage.setItem("i-love-open-converter-language", currentLanguage);
  document.querySelectorAll("[data-pt][data-en]").forEach((element) => {
    element.textContent = currentLanguage === "en" ? element.dataset.en : element.dataset.pt;
  });
  document.querySelectorAll("[data-i18n]").forEach((element) => {
    let value = messages[currentLanguage][element.dataset.i18n];
    if (value === undefined) return;
    if (element.id === "file-types") value = value.replace("{maxFileMb}", element.dataset.maxFileMb);
    if (element.id === "hero-title") element.innerHTML = value;
    else element.textContent = value;
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((element) => {
    element.placeholder = t(element.dataset.i18nPlaceholder);
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((element) => {
    element.setAttribute("aria-label", t(element.dataset.i18nAria));
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((element) => {
    element.setAttribute("placeholder", t(element.dataset.i18nPlaceholder));
  });
  updateDomainTheme(currentOperation);
  const isPdf = currentOperation.startsWith("pdf.");
  document.querySelector("#drop-title").textContent = t(isPdf ? "pdfDropTitle" : "imageDropTitle");
  const fileTypes = document.querySelector("#file-types");
  fileTypes.dataset.i18n = isPdf
    ? "pdfFileTypes"
    : currentOperation === "image.from_jpg"
      ? "jpgFileTypes"
      : currentOperation === "image.from_svg"
        ? "svgFileTypes"
        : currentOperation === "image.from_psd"
          ? "psdFileTypes"
        : currentOperation === "image.from_heic"
          ? "heicFileTypes"
          : currentOperation === "image.from_raw"
            ? "rawFileTypes"
          : "fileTypes";
  fileTypes.textContent = t(fileTypes.dataset.i18n).replace("{maxFileMb}", fileTypes.dataset.maxFileMb);
  if (currentErrorKey) jobStatusText.textContent = t(currentErrorKey);
  else if (currentStatusKey) jobStatusText.textContent = t(currentStatusKey);
  if (currentResultPayload && !jobResult.hidden) renderResult(currentResultPayload);
  if (blurPreviewBitmap) renderBlurRegions();
  if (pdfThumbGrid) pdfThumbGrid.setLanguage(currentLanguage);
  if (imageWatermarkPreview) imageWatermarkPreview.setLanguage(currentLanguage);
  if (operationTitles[currentOperation]) {
    const title = t(operationTitles[currentOperation]);
    document.querySelector("#converter-title").textContent = title;
    submitButton.querySelector("[data-i18n]").textContent = t(
      currentOperation.startsWith("pdf.") ? "pdfConvertButton" : currentOperation === "image.to_pdf" ? "imageToPdfButton" : operationTitles[currentOperation],
    );
  }
  updateFormatTarget();
  filterCatalog();
}

function updateFormatTarget() {
  const format = outputFormat.value === "JPEG" ? "JPG" : outputFormat.value;
  formatTarget.textContent = format;
  formatTargetIcon.textContent = format;
  document.querySelector('[data-option="quality"]').hidden = !(
    currentOperation === "image.compress"
    || (currentOperation === "image.crop" && ["JPEG", "WEBP"].includes(outputFormat.value))
  );
}

function syncOutputFormats(operation) {
  const allowed = operation === "image.from_jpg"
    ? ["PNG", "GIF"]
    : operation === "image.convert"
      ? ["PNG", "JPEG", "GIF", "WEBP"]
    : ["image.from_heic", "image.from_raw"].includes(operation)
      ? ["JPEG"]
      : ["PNG", "JPEG", "WEBP"];
  for (const option of outputFormat.options) {
    option.hidden = !allowed.includes(option.value);
  }
  if (!allowed.includes(outputFormat.value)) outputFormat.value = allowed[0];
}

const operationTitles = {
  "image.convert": "convertTitle",
  "image.from_jpg": "fromJpgTitle",
  "image.from_svg": "fromSvgTitle",
  "image.from_psd": "fromPsdTitle",
  "image.from_heic": "fromHeicTitle",
  "image.from_raw": "fromRawTitle",
  "image.watermark": "watermarkImageTitle",
  "image.resize": "resizeTitle",
  "image.compress": "compressImageTitle",
  "image.rotate": "rotateImageTitle",
  "image.meme": "memeTitle",
  "image.upscale": "upscaleTitle",
  "image.remove_background": "removeBackgroundTitle",
  "image.blur_faces": "blurFacesTitle",
  "image.blur_plates": "blurPlatesTitle",
  "image.blur_regions": "blurRegionsTitle",
  "image.editor": "editorTitle",
  "image.crop": "cropImageTitle",
  "pdf.merge": "mergeTitle", "pdf.split": "splitTitle", "pdf.rotate": "rotatePdfTitle",
  "pdf.compress": "compressPdfTitle", "pdf.to_image": "pdfToImageTitle", "image.to_pdf": "imageToPdfTitle",
};

function showToolChooser() {
  if (converterPanel) converterPanel.hidden = true;
  document.querySelectorAll("[data-tool]").forEach((tool) => {
    tool.classList.remove("active");
    tool.setAttribute("aria-pressed", "false");
  });
}

function selectTool(operation, userInitiated = false) {
  if (!operationTitles[operation]) operation = "image.convert";
  if (converterPanel) converterPanel.hidden = false;
  if (currentOperation !== operation) {
    selectedName.querySelectorAll("[data-pdf-password-index]").forEach((input) => {
      const file = currentFiles[Number(input.dataset.pdfPasswordIndex)];
      if (file) pdfPasswordByFile.set(file, "");
      input.value = "";
    });
    clearInterval(pollTimer);
    jobStatus.hidden = true;
    jobResult.hidden = true;
    resetButton.hidden = true;
    submitButton.disabled = false;
    currentStatusKey = null;
    currentErrorKey = null;
    currentResultPayload = null;
  }
  currentOperation = operation;
  updateDomainTheme(operation);
  blurRegionEditor.hidden = operation !== "image.blur_regions" || !currentFiles.length;
  if (operation === "image.blur_regions" && currentFiles.length) void loadBlurRegionPreview();
  if (operation === "image.crop" && currentFiles.length) loadImageCropPreview();
  else destroyImageCropper();
  syncOutputFormats(operation);
  syncWatermarkControls();
  if (operation === "image.meme") outputFormat.value = "JPEG";
  if (operation === "image.upscale") outputFormat.value = "PNG";
  if (operation === "image.remove_background") outputFormat.value = "PNG";
  if (operation === "image.blur_faces") outputFormat.value = "PNG";
  if (operation === "image.from_svg") outputFormat.value = "PNG";
  if (operation === "image.from_psd") outputFormat.value = "PNG";
  if (operation === "image.from_heic") outputFormat.value = "JPEG";
  if (operation === "image.from_raw") outputFormat.value = "JPEG";
  if (["image.blur_plates", "image.blur_regions"].includes(operation)) outputFormat.value = "PNG";
  document.querySelector('#extract-images-link').hidden = operation !== 'pdf.to_image';
  document.querySelectorAll("[data-tool]").forEach((tool) => {
    const selected = tool.dataset.tool === operation;
    tool.classList.toggle("active", selected);
    tool.setAttribute("aria-pressed", String(selected));
  });
  const title = t(operationTitles[operation]);
  document.querySelector("#converter-title").textContent = title;
  const submitKey = operation.startsWith("pdf.") ? "pdfConvertButton" : operation === "image.to_pdf" ? "imageToPdfButton" : operationTitles[operation];
  submitButton.querySelector("[data-i18n]").textContent = t(submitKey);
  document.querySelector('[data-option="resize-mode"]').hidden = operation !== "image.resize";
  const isResizePixels = operation === "image.resize" && resizeMode === "pixels";
  const isResizePercent = operation === "image.resize" && resizeMode === "percent";
  document.querySelector('[data-option="width"]').hidden = !isResizePixels;
  document.querySelector('[data-option="height"]').hidden = !isResizePixels;
  document.querySelector('[data-option="resize-lock-ratio"]').hidden = !isResizePixels;
  document.querySelector('[data-option="resize-pixel-presets"]').hidden = !isResizePixels;
  document.querySelector('[data-option="resize-percent"]').hidden = !isResizePercent;
  document.querySelector('[data-option="resize-percent-presets"]').hidden = !isResizePercent;
  if (operation === "image.resize") void loadResizeNaturalSize();
  else resizeDimensionsEl.hidden = true;
  document.querySelector('[data-option="crop-aspect"]').hidden = operation !== "image.crop";
  for (const name of ["crop-left", "crop-top", "crop-width", "crop-height"]) {
    const label = document.querySelector(`[data-option="${name}"]`);
    label.hidden = operation !== "image.crop";
    label.querySelector("input").required = operation === "image.crop";
  }
  document.querySelector('[data-option="quality"]').hidden = operation !== "image.compress"
    && !(operation === "image.crop" && ["JPEG", "WEBP"].includes(outputFormat.value));
  document.querySelector('[data-option="pdf-compression-profile"]').hidden = operation !== "pdf.compress";
  document.querySelector('[data-option="image-pdf-layout"]').hidden = operation !== "image.to_pdf";
  document.querySelector('[data-option="degrees"]').hidden = !["image.rotate", "pdf.rotate"].includes(operation);
  document.querySelector('[data-option="ranges"]').hidden = operation !== "pdf.split";
  if (splitModeGroup) splitModeGroup.hidden = operation !== "pdf.split";
  document.querySelector('[data-option="meme-top"]').hidden = operation !== "image.meme";
  document.querySelector('[data-option="meme-bottom"]').hidden = operation !== "image.meme";
  if (operation === "image.meme") submitButton.querySelector("[data-i18n]").textContent = t("memeButton");
  document.querySelector('[data-option="upscale-scale"]').hidden = operation !== "image.upscale";
  document.querySelector('[data-option="upscale-limit"]').hidden = operation !== "image.upscale";
  document.querySelector('[data-option="remove-background-note"]').hidden = operation !== "image.remove_background";
  document.querySelector('[data-option="blur-faces-note"]').hidden = operation !== "image.blur_faces";
  document.querySelector('[data-option="blur-plates-note"]').hidden = operation !== "image.blur_plates";
  document.querySelector('[data-option="blur-regions-note"]').hidden = operation !== "image.blur_regions";
  document.querySelector('[data-option="svg-note"]').hidden = operation !== "image.from_svg";
  document.querySelector('[data-option="psd-note"]').hidden = operation !== "image.from_psd";
  document.querySelector('[data-option="heic-note"]').hidden = operation !== "image.from_heic";
  document.querySelector('[data-option="raw-note"]').hidden = operation !== "image.from_raw";
  document.querySelectorAll('[data-option^="editor-"]').forEach((field) => {
    field.hidden = operation !== "image.editor";
  });
  formatRow.hidden = operation.startsWith("pdf.") || operation === "image.to_pdf";
  const isPdf = operation.startsWith("pdf.");
  fileInput.accept = operation === "image.from_raw"
    ? ".3fr,.ari,.arw,.bay,.cap,.cr2,.cr3,.crw,.dcr,.dcs,.dng,.drf,.eip,.erf,.fff,.gpr,.iiq,.k25,.kdc,.mdc,.mef,.mos,.mrw,.nef,.nrw,.orf,.pef,.ptx,.raf,.raw,.rw2,.rwl,.sr2,.srf,.srw"
    : operation === "image.from_heic"
    ? ".heic,.heif,.hif,image/heic,image/heif"
    : operation === "image.from_psd"
      ? ".psd,image/vnd.adobe.photoshop"
      : operation === "image.from_svg"
        ? ".svg,image/svg+xml"
        : isPdf
          ? ".pdf,application/pdf"
          : operation === "image.from_jpg"
            ? ".jpg,.jpeg,image/jpeg"
            : ".jpg,.jpeg,.png,.gif,.webp,.bmp,.tif,.tiff,image/jpeg,image/png,image/gif,image/webp,image/bmp,image/tiff";
  fileInput.multiple = ["pdf.merge", "pdf.compress", "pdf.rotate", "image.to_pdf"].includes(operation) || (operation.startsWith("image.") && operation !== "image.editor" && operation !== "image.meme" && operation !== "image.upscale" && operation !== "image.remove_background" && operation !== "image.blur_faces" && operation !== "image.blur_plates" && operation !== "image.blur_regions" && operation !== "image.from_svg" && operation !== "image.from_psd");
  document.querySelector("#drop-title").textContent = t(isPdf ? "pdfDropTitle" : "imageDropTitle");
  const fileTypes = document.querySelector("#file-types");
  fileTypes.dataset.i18n = isPdf ? "pdfFileTypes" : operation === "image.from_jpg" ? "jpgFileTypes" : operation === "image.from_svg" ? "svgFileTypes" : operation === "image.from_psd" ? "psdFileTypes" : operation === "image.from_heic" ? "heicFileTypes" : operation === "image.from_raw" ? "rawFileTypes" : "fileTypes";
  fileTypes.textContent = t(fileTypes.dataset.i18n).replace("{maxFileMb}", fileTypes.dataset.maxFileMb);
  document.querySelector("#converter-title").textContent = title;
  fileInput.value = "";
  if (operation !== "image.watermark") {
    watermarkImage.value = "";
    document.querySelector("#watermark-file-name").textContent = "";
  }
  showFiles([]);
  updateFormatTarget();
  if (userInitiated && converterPanel) {
    const nextUrl = new URL(window.location.href);
    nextUrl.searchParams.set("tool", operation);
    window.history.replaceState(null, "", nextUrl);
    converterPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function syncWatermarkControls() {
  const enabled = currentOperation === "image.watermark";
  const imageMode = enabled && watermarkKind.value === "image";
  const textMode = enabled && watermarkKind.value === "text";
  document.querySelector('[data-option="watermark-kind"]').hidden = !enabled;
  document.querySelector('[data-option="watermark-text"]').hidden = !textMode;
  document.querySelector('[data-option="watermark-file"]').hidden = !imageMode;
  document.querySelector('[data-option="watermark-position"]').hidden = !enabled;
  document.querySelector('[data-option="watermark-opacity"]').hidden = !enabled;
  watermarkText.required = textMode;
  watermarkImage.required = imageMode;
}

const categoryOperations = {
  workflows: [],
  organize: ["pdf.merge", "pdf.split", "pdf.rotate"],
  optimize: ["pdf.compress", "image.compress"],
  convert: ["pdf.to_image", "image.to_pdf", "image.convert", "image.from_jpg", "image.from_raw", "image.resize", "image.rotate"],
  edit: ["pdf.watermark", "pdf.page_numbers", "image.watermark"],
  security: [],
  intelligence: [],
  images: ["image.convert", "image.from_jpg", "image.from_svg", "image.from_psd", "image.from_heic", "image.from_raw", "image.resize", "image.compress", "image.rotate", "image.to_pdf", "image.meme", "image.upscale", "image.remove_background", "image.blur_faces", "image.editor", "image.crop", "image.watermark"],
  "img-optimize": ["image.resize", "image.compress", "image.rotate"],
  "img-edit": ["image.crop", "image.watermark", "image.editor", "image.remove_background"],
  "img-convert": ["image.convert", "image.from_jpg", "image.from_svg", "image.from_psd", "image.from_heic", "image.from_raw"],
  "img-create": ["image.meme", "image.upscale"],
  "img-security": ["image.blur_faces", "image.blur_plates", "image.blur_regions"],
};

const catalogTaskAliases = {
  "pdf.compress": ["diminuir tamanho", "reduzir tamanho", "comprimir pdf", "compactar pdf", "compress pdf", "reduce pdf size", "shrink pdf"],
  "image.compress": ["diminuir tamanho", "reduzir tamanho", "comprimir imagem", "compactar imagem", "compress image", "reduce image size", "shrink image"],
  "pdf.merge": ["juntar pdf", "unir pdf", "combinar pdf", "merge pdf", "merge pdfs", "combine pdfs", "join pdf"],
  "image.remove_background": ["remover fundo", "remover o fundo", "tirar fundo", "remove background", "background removal"],
};

function normalizeCatalogText(value) {
  return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
}

function setActiveCategory(category) {
  document.querySelectorAll(".category-chip").forEach((item) => {
    const selected = item.dataset.category === category;
    item.classList.toggle("active", selected);
    item.setAttribute("aria-pressed", String(selected));
  });
  activeCategory = category;
}

function filterCatalog() {
  const query = normalizeCatalogText(catalogSearchInput?.value || "");
  document.querySelectorAll(".tool-group").forEach((group) => {
    let shown = 0;
    group.querySelectorAll(".tool-card").forEach((card) => {
      const operation = card.dataset.tool || ((card.getAttribute("href") || "").includes("watermark") ? "pdf.watermark" : "pdf.page_numbers");
      const declared = card.dataset.catalogCategory;
      const matchesCategory = activeCategory === "all" ||
        (activeCategory === "images" && declared?.startsWith("img-")) ||
        (declared ? declared === activeCategory : (categoryOperations[activeCategory] || []).includes(operation));
      const searchableTerms = [card.textContent, ...(catalogTaskAliases[operation] || [])].map(normalizeCatalogText);
      const matchesSearch = !query || searchableTerms.some((term) => term.includes(query));
      const visible = matchesCategory && matchesSearch;
      card.hidden = !visible;
      if (visible) shown += 1;
    });
    group.hidden = shown === 0;
  });
  const visibleCount = document.querySelectorAll(".tool-card:not([hidden])").length;
  const countLabel = currentLanguage === "en"
    ? `${visibleCount} ${visibleCount === 1 ? "tool" : "tools"} found`
    : `${visibleCount} ${visibleCount === 1 ? "ferramenta encontrada" : "ferramentas encontradas"}`;
  document.querySelector("#catalog-result-count").textContent = countLabel;
  document.querySelector("#empty-category").hidden = visibleCount > 0;
}

document.querySelectorAll(".category-chip").forEach((chip) => chip.addEventListener("click", () => {
  setActiveCategory(chip.dataset.category);
  filterCatalog();
}));
if (catalogSearchInput) {
  catalogSearchInput.addEventListener("input", filterCatalog);
}
document.querySelector("[data-clear-catalog-filters]").addEventListener("click", () => {
  if (catalogSearchInput) catalogSearchInput.value = "";
  setActiveCategory("all");
  filterCatalog();
  catalogSearchInput?.focus();
});
document.querySelectorAll(".header-nav-link").forEach((link) => {
  link.addEventListener("click", () => {
    if (catalogSearchInput && catalogSearchInput.value) {
      catalogSearchInput.value = "";
    }
    const domain = link.dataset.domainLink;
    const targetCategory = domain === "image" ? "images" : "all";
    if (document.querySelector(`.category-chip[data-category="${targetCategory}"]`)) {
      setActiveCategory(targetCategory);
      filterCatalog();
    }
  });
});
document.querySelectorAll("[data-catalog-order]").forEach((card) => { card.style.order = card.dataset.catalogOrder; });

function formatBytes(size) {
  if (size < 1024 * 1024) return `${Math.max(1, Math.round(size / 1024))} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function revokePreviewUrls() {
  previewObjectUrls.forEach((url) => URL.revokeObjectURL(url));
  previewObjectUrls = [];
}

function fileBadgeLabel(file) {
  const ext = (file.name.split(".").pop() || "").toUpperCase();
  if (ext && ext.length <= 5) return ext;
  return currentOperation.startsWith("pdf.") ? "PDF" : "IMG";
}

function canRenderImagePreview(file) {
  const mime = (file.type || "").toLowerCase();
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  return mime.startsWith("image/") && !["heic", "heif", "hif", "psd"].includes(ext)
    || ["jpg", "jpeg", "png", "gif", "webp", "bmp", "svg"].includes(ext);
}

function createSheetPlaceholder(file) {
  const sheet = document.createElement("div");
  sheet.className = "file-sheet-doc";
  const badge = document.createElement("div");
  badge.className = "file-card-badge";
  badge.textContent = fileBadgeLabel(file);
  const lines = document.createElement("div");
  lines.className = "file-sheet-lines";
  lines.setAttribute("aria-hidden", "true");
  lines.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
  sheet.append(badge, lines);
  return sheet;
}

function bindFileCardDrag(item, fromIndex) {
  item.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || event.target.closest("button, input, label")) return;
    if (event.pointerType === "mouse") event.preventDefault();
    const startX = event.clientX;
    const startY = event.clientY;
    let dragging = false;
    let targetIndex = fromIndex;
    const cards = Array.from(selectedName.querySelectorAll("li[data-file-index]"));

    const clearDropMarks = () => {
      cards.forEach((card) => card.classList.remove("is-drop-target"));
    };

    const findTargetIndex = (clientX, clientY) => {
      for (const card of cards) {
        const rect = card.getBoundingClientRect();
        if (clientX >= rect.left && clientX <= rect.right && clientY >= rect.top && clientY <= rect.bottom) {
          return Number(card.dataset.fileIndex);
        }
      }
      return targetIndex;
    };

    const onMove = (moveEvent) => {
      if (!dragging) {
        if (Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY) < 6) return;
        dragging = true;
        item.classList.add("is-dragging");
      }
      const nextTarget = findTargetIndex(moveEvent.clientX, moveEvent.clientY);
      if (nextTarget !== targetIndex) {
        targetIndex = nextTarget;
      }
      clearDropMarks();
      if (targetIndex !== fromIndex) {
        cards[targetIndex]?.classList.add("is-drop-target");
      }
    };

    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      item.classList.remove("is-dragging");
      clearDropMarks();
      if (dragging && targetIndex !== fromIndex) {
        const next = [...currentFiles];
        const [moved] = next.splice(fromIndex, 1);
        next.splice(targetIndex, 0, moved);
        showFiles(next);
      }
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  });
}

function refreshImageWatermarkPreview() {
  if (imageWatermarkPreview) {
    imageWatermarkPreview.destroy();
    imageWatermarkPreview = null;
  }
  if (watermarkBgUrl) {
    URL.revokeObjectURL(watermarkBgUrl);
    watermarkBgUrl = null;
  }
  if (
    currentOperation !== "image.watermark"
    || !currentFiles.length
    || !canRenderImagePreview(currentFiles[0])
    || typeof window.createWatermarkPreview !== "function"
  ) return;
  watermarkBgUrl = URL.createObjectURL(currentFiles[0]);
  imageWatermarkPreview = window.createWatermarkPreview({
    container: watermarkPreviewPanel,
    positionSelect: document.querySelector("#watermark-position"),
    lang: currentLanguage,
  });
  imageWatermarkPreview.setBackgroundUrl(watermarkBgUrl);
  syncImageWatermarkOverlay();
}

function syncImageWatermarkOverlay() {
  if (!imageWatermarkPreview) return;
  imageWatermarkPreview.setWatermark({
    kind: watermarkKind.value,
    text: watermarkText.value,
    imageUrl: watermarkOverlayUrl,
    opacity: Number(document.querySelector("#watermark-opacity").value) / 100,
    color: "#ffffff",
  });
}

function refreshPdfThumbnailGrid() {
  if (pdfThumbGrid) {
    pdfThumbGrid.destroy();
    pdfThumbGrid = null;
  }
  pdfPageRotations = {};
  if (
    !["pdf.split", "pdf.rotate"].includes(currentOperation)
    || currentFiles.length !== 1
    || typeof window.createPdfThumbnailGrid !== "function"
  ) return;
  pdfThumbGrid = window.createPdfThumbnailGrid({
    container: pdfThumbnailPanel,
    file: currentFiles[0],
    mode: currentOperation === "pdf.split" ? "select" : "rotate",
    initialRanges: rangesInput ? rangesInput.value : "",
    lang: currentLanguage,
    getPassword: () => pdfPasswordByFile.get(currentFiles[0]) || "",
    onPasswordError: (code, fileIndex) => {
      formError.textContent = t(apiErrorKey(code));
      formError.hidden = false;
      if (Number.isInteger(fileIndex)) {
        selectedName.querySelector(`[data-pdf-password-index="${fileIndex}"]`)?.focus();
      }
    },
    onRangesChange: (value) => {
      if (rangesInput) rangesInput.value = value;
    },
    onRotationsChange: (map) => {
      pdfPageRotations = map;
    },
  });
}

if (rangesInput) {
  rangesInput.addEventListener("input", () => {
    if (pdfThumbGrid) pdfThumbGrid.syncFromRanges(rangesInput.value);
  });
}

function showFiles(files) {
  resetCompare();
  const incoming = Array.from(files || []);
  if (currentOperation === "image.editor" && incoming.length > 1) {
    formError.textContent = t("editorOneImage");
    formError.hidden = false;
    return;
  }
  selectedName.querySelectorAll("[data-pdf-password-index]").forEach((input) => {
    const previousFile = currentFiles[Number(input.dataset.pdfPasswordIndex)];
    if (previousFile) pdfPasswordByFile.set(previousFile, input.value);
  });
  revokePreviewUrls();
  currentFiles = incoming;
  if (currentOperation === "image.blur_regions") void loadBlurRegionPreview();
  if (currentOperation === "image.crop") loadImageCropPreview();
  else destroyImageCropper();
  void updateUpscaleDimensions();
  selectedFile.hidden = currentFiles.length === 0;
  dropZone.hidden = currentFiles.length > 0;
  if (addMoreButton) {
    addMoreButton.hidden = !fileInput.multiple || currentFiles.length === 0;
  }
  if (currentFiles.length) {
    selectedName.replaceChildren();
    currentFiles.forEach((file, index) => {
      const item = document.createElement("li");

      const removeSingle = document.createElement("button");
      removeSingle.type = "button";
      removeSingle.className = "file-remove-item";
      removeSingle.dataset.removeIndex = String(index);
      removeSingle.textContent = "×";
      removeSingle.setAttribute("aria-label", t("removeSingleFile").replace("{name}", file.name));
      removeSingle.addEventListener("click", () => {
        const next = currentFiles.filter((_, itemIndex) => itemIndex !== index);
        if (!next.length) fileInput.value = "";
        showFiles(next);
      });
      item.append(removeSingle);

      const previewBox = document.createElement("div");
      previewBox.className = "file-card-preview";
      if (canRenderImagePreview(file) && file.size > 32) {
        const thumb = document.createElement("img");
        const url = URL.createObjectURL(file);
        previewObjectUrls.push(url);
        thumb.src = url;
        thumb.alt = "";
        thumb.draggable = false;
        thumb.loading = "lazy";
        thumb.decoding = "async";
        thumb.width = 120;
        thumb.height = 96;
        thumb.addEventListener("error", () => {
          previewBox.replaceChildren(createSheetPlaceholder(file));
        });
        previewBox.append(thumb);
      } else {
        previewBox.append(createSheetPlaceholder(file));
      }

      const meta = document.createElement("div");
      meta.className = "file-card-meta";
      const name = document.createElement("span");
      name.textContent = file.name;
      name.title = file.name;
      const reorderable = ["pdf.merge", "image.to_pdf"].includes(currentOperation);
      const sizeSub = document.createElement("small");
      sizeSub.className = "file-card-sub";
      sizeSub.textContent = reorderable && currentFiles.length > 1
        ? `#${index + 1} · ${formatBytes(file.size || 0)}`
        : formatBytes(file.size || 0);
      meta.append(name, sizeSub);

      if (["pdf.merge", "pdf.split"].includes(currentOperation)) {
        const passwordLabel = document.createElement("label");
        passwordLabel.className = "file-password-field";
        passwordLabel.textContent = t("pdfPasswordLabel");
        const passwordInput = document.createElement("input");
        passwordInput.type = "password";
        passwordInput.autocomplete = "off";
        passwordInput.spellcheck = false;
        passwordInput.maxLength = 1024;
        passwordInput.dataset.pdfPasswordIndex = String(index);
        passwordInput.setAttribute("aria-label", `${t("pdfPasswordLabel")}: ${file.name}`);
        passwordInput.value = pdfPasswordByFile.get(file) || "";
        passwordInput.addEventListener("input", () => pdfPasswordByFile.set(file, passwordInput.value));
        passwordInput.addEventListener("change", () => {
          if (currentOperation === "pdf.split" && index === 0) {
            clearError();
            refreshPdfThumbnailGrid();
          }
        });
        passwordLabel.append(passwordInput);
        meta.append(passwordLabel);
      }

      item.append(previewBox, meta);

      if (reorderable) {
        item.dataset.fileIndex = String(index);
        if (currentFiles.length > 1) {
          item.classList.add("is-draggable");
          bindFileCardDrag(item, index);
        }
        const controls = document.createElement("div");
        controls.className = "file-card-controls";
        for (const [direction, key, delta] of [["up", "moveUp", -1], ["down", "moveDown", 1]]) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = direction === "up" ? "↑" : "↓";
          button.setAttribute("aria-label", t(key));
          button.disabled = index + delta < 0 || index + delta >= currentFiles.length;
          button.addEventListener("click", () => {
            const next = [...currentFiles];
            [next[index], next[index + delta]] = [next[index + delta], next[index]];
            showFiles(next);
          });
          controls.append(button);
        }
        item.append(controls);
      }
      selectedName.append(item);
    });
    const totalSize = currentFiles.reduce((sum, file) => sum + file.size, 0);
    selectedSize.textContent = `${currentFiles.length} · ${formatBytes(totalSize)}`;
  }
  if (currentOperation === "image.resize") void loadResizeNaturalSize();
  refreshPdfThumbnailGrid();
  refreshImageWatermarkPreview();
  clearError();
}

function estimatedResizeOutput() {
  if (resizeMode === "percent") {
    const pct = Number(resizePercentInput.value);
    if (!Number.isFinite(pct) || pct < 1) return null;
    if (!resizeNaturalSize) return { percent: pct };
    return {
      width: Math.max(1, Math.round((resizeNaturalSize.width * pct) / 100)),
      height: Math.max(1, Math.round((resizeNaturalSize.height * pct) / 100)),
    };
  }
  const w = Number(resizeWidthInput.value);
  const h = Number(resizeHeightInput.value);
  const hasW = resizeWidthInput.value !== "" && Number.isFinite(w) && w >= 1;
  const hasH = resizeHeightInput.value !== "" && Number.isFinite(h) && h >= 1;
  if (!hasW && !hasH) return null;
  if (!resizeNaturalSize) {
    return hasW && hasH ? { width: Math.round(w), height: Math.round(h) } : null;
  }
  if (!resizeLockRatio.checked && hasW && hasH) {
    return { width: Math.round(w), height: Math.round(h) };
  }
  const targetW = hasW ? w : resizeNaturalSize.width;
  const targetH = hasH ? h : resizeNaturalSize.height;
  const scale = Math.min(targetW / resizeNaturalSize.width, targetH / resizeNaturalSize.height);
  return {
    width: Math.max(1, Math.round(resizeNaturalSize.width * scale)),
    height: Math.max(1, Math.round(resizeNaturalSize.height * scale)),
  };
}

function updateResizePreview() {
  if (currentOperation !== "image.resize" || !currentFiles.length) {
    resizeDimensionsEl.hidden = true;
    return;
  }
  const est = estimatedResizeOutput();
  if (!est) {
    resizeDimensionsEl.hidden = true;
    return;
  }
  if (est.percent !== undefined) {
    resizeDimensionsEl.textContent = t("resizePercentBatch").replace("{percent}", est.percent);
    resizeDimensionsEl.hidden = false;
    return;
  }
  resizeDimensionsEl.textContent = t("resizeDimensions")
    .replace("{width}", est.width.toLocaleString(currentLanguage))
    .replace("{height}", est.height.toLocaleString(currentLanguage))
    .replace("{megapixels}", ((est.width * est.height) / 1_000_000).toLocaleString(currentLanguage, { maximumFractionDigits: 2 }));
  resizeDimensionsEl.hidden = false;
}

async function loadResizeNaturalSize() {
  const requestId = ++resizeSizeRequestId;
  resizeNaturalSize = null;
  if (currentOperation !== "image.resize" || !currentFiles.length || !canRenderImagePreview(currentFiles[0])) {
    updateResizePreview();
    return;
  }
  try {
    const bitmap = await createImageBitmap(currentFiles[0]);
    if (requestId !== resizeSizeRequestId) {
      bitmap.close();
      return;
    }
    resizeNaturalSize = { width: bitmap.width, height: bitmap.height };
    bitmap.close();
    if (!resizeWidthInput.value && !resizeHeightInput.value) {
      resizeWidthInput.placeholder = String(resizeNaturalSize.width);
      resizeHeightInput.placeholder = String(resizeNaturalSize.height);
    }
    updateResizePreview();
  } catch {
    resizeNaturalSize = null;
    updateResizePreview();
  }
}

function setResizeMode(mode) {
  resizeMode = mode === "percent" ? "percent" : "pixels";
  resizeModeButtons.forEach((btn) => {
    const active = btn.dataset.resizeMode === resizeMode;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
  if (currentOperation === "image.resize") {
    const isPixels = resizeMode === "pixels";
    document.querySelector('[data-option="width"]').hidden = !isPixels;
    document.querySelector('[data-option="height"]').hidden = !isPixels;
    document.querySelector('[data-option="resize-lock-ratio"]').hidden = !isPixels;
    document.querySelector('[data-option="resize-pixel-presets"]').hidden = !isPixels;
    document.querySelector('[data-option="resize-percent"]').hidden = isPixels;
    document.querySelector('[data-option="resize-percent-presets"]').hidden = isPixels;
    updateResizePreview();
  }
}

resizeModeButtons.forEach((btn) => {
  btn.addEventListener("click", () => setResizeMode(btn.dataset.resizeMode));
});

resizeWidthInput.addEventListener("input", () => {
  if (resizeLockRatio.checked && resizeNaturalSize && resizeWidthInput.value !== "") {
    const w = Number(resizeWidthInput.value);
    if (Number.isFinite(w) && w >= 1) {
      resizeHeightInput.value = String(Math.max(1, Math.round((w * resizeNaturalSize.height) / resizeNaturalSize.width)));
    }
  }
  updateResizePreview();
});

resizeHeightInput.addEventListener("input", () => {
  if (resizeLockRatio.checked && resizeNaturalSize && resizeHeightInput.value !== "") {
    const h = Number(resizeHeightInput.value);
    if (Number.isFinite(h) && h >= 1) {
      resizeWidthInput.value = String(Math.max(1, Math.round((h * resizeNaturalSize.width) / resizeNaturalSize.height)));
    }
  }
  updateResizePreview();
});

resizeLockRatio.addEventListener("change", () => {
  if (resizeLockRatio.checked && resizeNaturalSize && resizeWidthInput.value !== "") {
    const w = Number(resizeWidthInput.value);
    if (Number.isFinite(w) && w >= 1) {
      resizeHeightInput.value = String(Math.max(1, Math.round((w * resizeNaturalSize.height) / resizeNaturalSize.width)));
    }
  }
  updateResizePreview();
});

resizePercentInput.addEventListener("input", () => {
  resizePercentPresetButtons.forEach((btn) => {
    const active = btn.dataset.resizePercent === resizePercentInput.value;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
  updateResizePreview();
});

resizePercentPresetButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    resizePercentInput.value = btn.dataset.resizePercent;
    resizePercentPresetButtons.forEach((item) => {
      const active = item === btn;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    updateResizePreview();
  });
});

resizePixelPresetButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    resizeWidthInput.value = btn.dataset.resizeWidth || "";
    resizeHeightInput.value = btn.dataset.resizeHeight || "";
    if (!resizeHeightInput.value && resizeLockRatio.checked && resizeNaturalSize) {
      const w = Number(resizeWidthInput.value);
      if (Number.isFinite(w) && w >= 1) {
        resizeHeightInput.value = String(Math.max(1, Math.round((w * resizeNaturalSize.height) / resizeNaturalSize.width)));
      }
    }
    updateResizePreview();
  });
});

let dimensionRequestId = 0;
async function updateUpscaleDimensions() {
  const preview = document.querySelector("#upscale-dimensions");
  const requestId = ++dimensionRequestId;
  preview.hidden = true;
  if (currentOperation !== "image.upscale" || !currentFiles.length) return;
  try {
    const bitmap = await createImageBitmap(currentFiles[0]);
    if (requestId !== dimensionRequestId || currentOperation !== "image.upscale") {
      bitmap.close();
      return;
    }
    const scale = Number(document.querySelector("#upscale-scale").value);
    const width = bitmap.width * scale;
    const height = bitmap.height * scale;
    bitmap.close();
    preview.textContent = t("upscaleDimensions")
      .replace("{width}", width.toLocaleString(currentLanguage))
      .replace("{height}", height.toLocaleString(currentLanguage))
      .replace("{megapixels}", ((width * height) / 1_000_000).toLocaleString(currentLanguage, { maximumFractionDigits: 2 }));
    preview.hidden = false;
  } catch {
    preview.hidden = true;
  }
}

function clearError() {
  formError.hidden = true;
  formError.textContent = "";
}

function showError(key, passwordFileIndex = null) {
  currentErrorKey = key;
  currentStatusKey = null;
  clearInterval(pollTimer);
  jobSpinner.hidden = true;
  jobStatus.hidden = false;
  jobStatusText.textContent = t(key);
  jobResult.hidden = true;
  resetButton.hidden = false;
  formError.hidden = true;
  submitButton.disabled = false;
  if (Number.isInteger(passwordFileIndex)) {
    selectedName.querySelector(`[data-pdf-password-index="${passwordFileIndex}"]`)?.focus();
  }
}

function apiErrorKey(code) {
  if (code === "page_limit_exceeded" && currentOperation === "pdf.split") {
    return "splitPageLimitExceeded";
  }
  const codes = {
    invalid_file: "invalidFile", unsupported_format: "unsupportedFormat", file_too_large: "fileTooLarge",
    request_too_large: "requestTooLarge", processing_failed: "processingFailed", invalid_options: "invalidOptions",
    too_many_files: "tooManyFiles",
    crop_out_of_bounds: "cropOutOfBounds", no_plates_detected: "noPlatesDetected",
    svg_unavailable: "svgUnavailable", psd_unavailable: "psdUnavailable",
    heic_unavailable: "heicUnavailable", raw_unavailable: "rawUnavailable", image_too_large: "heicTooLarge", raw_image_too_large: "rawTooLarge",
    pdf_password_required: "pdfPasswordRequired", pdf_password_invalid: "pdfPasswordInvalid",
    credential_handoff_expired: "credentialHandoffExpired",
  };
  return codes[code] || "genericError";
}

function renderBlurRegions() {
  if (!blurPreviewBitmap) return;
  if (blurRegionController) blurRegionController.setRegions(blurRegions);
  blurRegionCount.textContent = t("blurRegionsSelected").replace("{count}", blurRegions.length);
  blurRegionList.replaceChildren();
  blurRegions.forEach((_, index) => {
    const item = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = String(index + 1);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", t("blurRegionRemove").replace("{index}", index + 1));
    remove.addEventListener("click", () => { blurRegions.splice(index, 1); renderBlurRegions(); });
    item.append(label, remove);
    blurRegionList.append(item);
  });
}

async function loadBlurRegionPreview() {
  const request = ++blurPreviewRequest;
  blurRegions = [];
  blurPreviewBitmap?.close();
  blurPreviewBitmap = null;
  blurRegionEditor.hidden = currentOperation !== "image.blur_regions" || !currentFiles.length;
  blurRegionList.replaceChildren();
  if (blurRegionEditor.hidden) return;
  if (!blurRegionController && typeof window.createRegionEditor === "function") {
    blurRegionController = window.createRegionEditor({
      canvas: blurRegionCanvas,
      maxRegions: 20,
      minSidePx: 4,
      onChange: (next) => {
        blurRegions = next;
        clearError();
        renderBlurRegions();
      },
      onTooSmall: () => {
        formError.textContent = t("blurRegionTooSmall");
        formError.hidden = false;
      },
      onLimit: () => {
        formError.textContent = t("blurRegionLimit");
        formError.hidden = false;
      },
    });
  }
  try {
    const bitmap = await createImageBitmap(currentFiles[0]);
    if (request !== blurPreviewRequest || currentOperation !== "image.blur_regions") { bitmap.close(); return; }
    blurPreviewBitmap = bitmap;
    if (blurRegionController) blurRegionController.setBitmap(bitmap, 1600);
    renderBlurRegions();
  } catch {
    if (request === blurPreviewRequest) { blurRegionEditor.hidden = true; formError.textContent = t("previewFailed"); formError.hidden = false; }
  }
}

document.querySelector("#blur-region-clear").addEventListener("click", () => { blurRegions = []; renderBlurRegions(); });

function destroyImageCropper() {
  imageCropRequest += 1;
  if (imageCropper) {
    imageCropper.destroy();
    imageCropper = null;
  }
  if (imageCropUrl) {
    URL.revokeObjectURL(imageCropUrl);
    imageCropUrl = null;
  }
  if (imageCropPreview) {
    imageCropPreview.onload = null;
    imageCropPreview.onerror = null;
    imageCropPreview.removeAttribute("src");
  }
  if (imageCropEditor) imageCropEditor.hidden = true;
}

function loadImageCropPreview() {
  destroyImageCropper();
  if (currentOperation !== "image.crop" || !currentFiles.length || !canRenderImagePreview(currentFiles[0])) return;
  const request = ++imageCropRequest;
  imageCropEditor.hidden = false;
  imageCropUrl = URL.createObjectURL(currentFiles[0]);
  imageCropPreview.onload = () => {
    if (request !== imageCropRequest || currentOperation !== "image.crop" || typeof Cropper !== "function") return;
    imageCropper = new Cropper(imageCropPreview, {
      viewMode: 1,
      autoCropArea: 0.8,
      responsive: true,
      background: false,
      guides: true,
      movable: true,
      zoomable: false,
      scalable: false,
      rotatable: false,
      aspectRatio: imageCropAspectRatio,
      crop(event) {
        if (isSyncingImageCrop) return;
        cropInputs[0].value = String(Math.max(0, Math.round(event.detail.x)));
        cropInputs[1].value = String(Math.max(0, Math.round(event.detail.y)));
        cropInputs[2].value = String(Math.max(1, Math.round(event.detail.width)));
        cropInputs[3].value = String(Math.max(1, Math.round(event.detail.height)));
      },
    });
  };
  imageCropPreview.onerror = () => {
    if (request === imageCropRequest) destroyImageCropper();
  };
  imageCropPreview.src = imageCropUrl;
}

cropInputs.forEach((input) => {
  input.addEventListener("input", () => {
    if (!imageCropper) return;
    const [left, top, width, height] = cropInputs.map((el) => Number(el.value));
    if (![left, top, width, height].every(Number.isFinite) || left < 0 || top < 0 || width < 1 || height < 1) return;
    isSyncingImageCrop = true;
    imageCropper.setData({ x: left, y: top, width, height });
    isSyncingImageCrop = false;
  });
});

cropAspectButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const raw = button.dataset.cropAspect;
    imageCropAspectRatio = raw === "free" ? NaN : Number(raw);
    cropAspectButtons.forEach((item) => {
      const active = item === button;
      item.classList.toggle("active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    if (imageCropper) imageCropper.setAspectRatio(imageCropAspectRatio);
  });
});

function summarizeSizes(before, after) {
  if (!Number.isFinite(before) || !Number.isFinite(after) || before <= 0 || after < 0) return null;
  if (after >= before) return { kind: "none", percent: 0, saved: 0 };
  const ratio = (before - after) / before;
  return {
    kind: ratio < 0.01 ? "tiny" : "saved",
    percent: Math.round(ratio * 100),
    saved: before - after,
  };
}

function renderResultSummary(payload) {
  const file = payload.files?.[0];
  const summary = ["image.compress", "pdf.compress"].includes(currentOperation)
    ? summarizeSizes(payload.input_size_bytes, file?.size_bytes)
    : null;
  resultSummary.hidden = !summary;
  if (!summary) return;
  const headline = {
    saved: t("summarySaved").replace("{percent}", summary.percent),
    tiny: t("summarySavedTiny"),
    none: t("summaryNoGain"),
  }[summary.kind];
  resultSummary.dataset.kind = summary.kind;
  resultSummary.style.setProperty("--saved", `${summary.kind === "saved" ? summary.percent : 0}%`);
  resultSummaryHeadline.textContent = headline;
  resultSummaryDetail.textContent = summary.kind === "none"
    ? `${formatBytes(payload.input_size_bytes)} → ${formatBytes(file.size_bytes)} · ${t("summaryNoGainHint")}`
    : t("summaryDetail")
        .replace("{before}", formatBytes(payload.input_size_bytes))
        .replace("{after}", formatBytes(file.size_bytes))
        .replace("{saved}", formatBytes(summary.saved));
}

const compareOperations = ["image.resize", "image.compress", "image.upscale"];
const compareImageTypes = /\.(png|jpe?g|webp|gif|bmp)$/i;
let compareBeforeUrl = null;
let compareRequest = 0;
let compareInfo = null;

function resetCompare() {
  compareRequest += 1;
  compareInfo = null;
  compare.hidden = true;
  compareBefore.removeAttribute("src");
  compareAfter.removeAttribute("src");
  if (compareBeforeUrl) {
    URL.revokeObjectURL(compareBeforeUrl);
    compareBeforeUrl = null;
  }
}

function setComparePosition(value) {
  const position = Math.min(100, Math.max(0, Number(value) || 0));
  compareStage.style.setProperty("--position", `${position}%`);
  compareRange.value = String(position);
}

function updateCompareCaption() {
  if (!compareInfo) return;
  compareCaption.textContent = t("compareCaption")
    .replace("{bw}", compareInfo.before.width).replace("{bh}", compareInfo.before.height)
    .replace("{bs}", formatBytes(compareInfo.before.size))
    .replace("{aw}", compareInfo.after.width).replace("{ah}", compareInfo.after.height)
    .replace("{as}", formatBytes(compareInfo.after.size));
}

function loadCompareImage(image, source) {
  return new Promise((resolve, reject) => {
    image.onload = resolve;
    image.onerror = reject;
    image.src = source;
  });
}

async function renderCompare(payload) {
  if (compareInfo && compareInfo.payload === payload) {
    updateCompareCaption();
    return;
  }
  resetCompare();
  const file = payload.files?.[0];
  const original = currentFiles[0];
  if (
    !compareOperations.includes(currentOperation) || currentFiles.length !== 1 || !original
    || !canRenderImagePreview(original) || !compareImageTypes.test(file?.name || "")
  ) return;
  const request = compareRequest;
  const beforeUrl = URL.createObjectURL(original);
  try {
    await Promise.all([
      loadCompareImage(compareBefore, beforeUrl),
      loadCompareImage(compareAfter, payload.download_url),
    ]);
  } catch {
    URL.revokeObjectURL(beforeUrl);
    if (request === compareRequest) resetCompare();
    return;
  }
  const sameAspect = Math.abs(
    (compareBefore.naturalWidth / compareBefore.naturalHeight)
      / (compareAfter.naturalWidth / compareAfter.naturalHeight) - 1,
  ) <= 0.02;
  if (request !== compareRequest || !sameAspect) {
    URL.revokeObjectURL(beforeUrl);
    if (request === compareRequest) resetCompare();
    return;
  }
  compareBeforeUrl = beforeUrl;
  compareInfo = {
    payload,
    before: { width: compareBefore.naturalWidth, height: compareBefore.naturalHeight, size: original.size },
    after: { width: compareAfter.naturalWidth, height: compareAfter.naturalHeight, size: file.size_bytes },
  };
  compareStage.style.aspectRatio = `${compareAfter.naturalWidth} / ${compareAfter.naturalHeight}`;
  setComparePosition(50);
  updateCompareCaption();
  compare.hidden = false;
}

compareRange.addEventListener("input", () => setComparePosition(compareRange.value));
compareStage.addEventListener("pointerdown", (event) => {
  const move = (moveEvent) => {
    const box = compareStage.getBoundingClientRect();
    if (box.width > 0) setComparePosition(((moveEvent.clientX - box.left) / box.width) * 100);
  };
  compareStage.setPointerCapture(event.pointerId);
  move(event);
  compareStage.addEventListener("pointermove", move);
  const stop = () => compareStage.removeEventListener("pointermove", move);
  compareStage.addEventListener("pointerup", stop, { once: true });
  compareStage.addEventListener("pointercancel", stop, { once: true });
});

function renderResult(payload) {
  const file = payload.files?.[0];
  resultName.textContent = file?.name || "";
  renderResultSummary(payload);
  void renderCompare(payload);
  downloadButton.href = payload.download_url;
  void import("./result-retention.js").then(({ showRetention }) => {
    if (downloadButton.getAttribute("href") === payload.download_url) {
      showRetention(jobResult, downloadButton, payload, () => {
        currentResultPayload = null;
        compare.hidden = true;
      });
    }
  });
  if (window.ToolChaining) {
    window.ToolChaining.renderNextTools({
      container: nextToolsBar,
      downloadUrl: payload.download_url,
      filename: file?.name || "",
      currentTool: currentOperation,
      lang: currentLanguage,
      onSelectHomeTool: (nextTool, nextFile) => {
        selectTool(nextTool, true);
        showFiles([nextFile]);
      },
    });
  }
}

async function pollJob(statusUrl) {
  try {
    const response = await fetch(statusUrl, { headers: { Accept: "application/json" } });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error?.code || "genericError");
    if (payload.state === "queued") {
      currentStatusKey = "queued";
      currentErrorKey = null;
      jobStatusText.textContent = t("queued");
      return;
    }
    if (payload.state === "processing") {
      currentStatusKey = "processing";
      currentErrorKey = null;
      jobStatusText.textContent = t("processing");
      return;
    }
    if (payload.state === "failed") {
      showError(apiErrorKey(payload.error?.code), payload.error?.file_index);
      return;
    }
    if (payload.state === "succeeded") {
      currentStatusKey = "succeeded";
      currentErrorKey = null;
      currentResultPayload = payload;
      clearInterval(pollTimer);
      jobSpinner.hidden = true;
      jobStatusText.textContent = t("succeeded");
      renderResult(payload);
      jobResult.hidden = false;
      resetButton.hidden = false;
      submitButton.disabled = false;
    }
  } catch (error) {
    showError(error.message === "job_not_found" ? "genericError" : "conversionFailed");
  }
}

fileInput.addEventListener("change", () => {
  const picked = Array.from(fileInput.files || []);
  if (appendNextSelection && fileInput.multiple && currentFiles.length) {
    appendNextSelection = false;
    showFiles([...currentFiles, ...picked]);
  } else {
    appendNextSelection = false;
    showFiles(picked);
  }
});
if (addMoreButton) {
  addMoreButton.addEventListener("click", () => {
    appendNextSelection = true;
    fileInput.value = "";
    fileInput.click();
  });
}
watermarkKind.addEventListener("change", () => {
  syncWatermarkControls();
  syncImageWatermarkOverlay();
});
watermarkText.addEventListener("input", syncImageWatermarkOverlay);
watermarkImage.addEventListener("change", () => {
  document.querySelector("#watermark-file-name").textContent = watermarkImage.files[0]?.name || "";
  if (watermarkOverlayUrl) {
    URL.revokeObjectURL(watermarkOverlayUrl);
    watermarkOverlayUrl = null;
  }
  if (watermarkImage.files[0]) watermarkOverlayUrl = URL.createObjectURL(watermarkImage.files[0]);
  syncImageWatermarkOverlay();
});
document.querySelector("#watermark-opacity").addEventListener("input", (event) => {
  document.querySelector("#watermark-opacity-value").textContent = `${event.target.value}%`;
  syncImageWatermarkOverlay();
});
document.querySelector("#remove-file").addEventListener("click", () => {
  fileInput.value = "";
  showFiles([]);
});
document.querySelectorAll("[data-tool]").forEach((tool) => {
  tool.addEventListener("click", () => selectTool(tool.dataset.tool, true));
});
document.querySelectorAll("[data-starter-tool]").forEach((starter) => {
  starter.addEventListener("click", () => selectTool(starter.dataset.starterTool, true));
});
outputFormat.addEventListener("change", updateFormatTarget);
languageSelect.addEventListener("change", () => applyLanguage(languageSelect.value));
document.querySelector("#upscale-scale").addEventListener("change", () => void updateUpscaleDimensions());
document.querySelector("#year").textContent = new Date().getFullYear();

for (const eventName of ["dragenter", "dragover"]) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add("dragover");
  });
}
for (const eventName of ["dragleave", "drop"]) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragover");
  });
}
dropZone.addEventListener("drop", (event) => showFiles(event.dataTransfer.files));

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  if (!currentFiles.length) {
    formError.textContent = t("selectFile");
    formError.hidden = false;
    fileInput.focus();
    return;
  }
  if (currentOperation === "pdf.split" && !rangesInput.value.trim()) {
    formError.textContent = t("splitEmptySelection");
    formError.hidden = false;
    if (!pdfThumbGrid?.focusSelectAll()) rangesInput.focus();
    return;
  }
  if (currentOperation === "image.blur_regions" && !blurRegions.length) {
    formError.textContent = t("blurRegionRequired"); formError.hidden = false; return;
  }
  if (currentOperation === "image.resize") {
    const est = estimatedResizeOutput();
    if (est && est.width && est.height && est.width * est.height > MAX_RESIZE_OUTPUT_PIXELS) {
      formError.textContent = t("resizeTooLarge");
      formError.hidden = false;
      return;
    }
  }
  if (currentOperation === "image.editor" &&
      !document.querySelector("#editor-text").value.trim() &&
      document.querySelector("#editor-filter").value === "original" &&
      document.querySelector("#editor-frame").value === "none" &&
      document.querySelector("#editor-sticker").value === "none") {
    formError.textContent = t("invalidOptions");
    formError.hidden = false;
    return;
  }
  clearInterval(pollTimer);
  jobResult.hidden = true;
  resetButton.hidden = true;
  jobStatus.hidden = false;
  jobSpinner.hidden = false;
  jobStatusText.textContent = t("queued");
  currentStatusKey = "queued";
  currentErrorKey = null;
  currentResultPayload = null;
  submitButton.disabled = true;
  const body = new FormData();
  const options = currentOperation === "pdf.compress"
    ? { profile: document.querySelector("#pdf-compression-profile").value }
    : currentOperation === "image.to_pdf"
      ? {}
      : { format: outputFormat.value };
  if (currentOperation === "image.blur_regions") options.regions = blurRegions;
  if (currentOperation === "image.meme") {
    options.top_text = document.querySelector("#meme-top-text").value;
    options.bottom_text = document.querySelector("#meme-bottom-text").value;
  }
  if (currentOperation === "image.upscale") options.scale = document.querySelector("#upscale-scale").value;
  if (currentOperation === "image.resize") {
    if (resizeMode === "percent") {
      if (resizePercentInput.value) options.percent = resizePercentInput.value;
    } else {
      if (resizeWidthInput.value) options.width = resizeWidthInput.value;
      if (resizeHeightInput.value) options.height = resizeHeightInput.value;
      options.keep_aspect = resizeLockRatio.checked;
    }
  }
  if (currentOperation === "image.crop") {
    options.left = document.querySelector("#crop-left").value;
    options.top = document.querySelector("#crop-top").value;
    options.width = document.querySelector("#crop-width").value;
    options.height = document.querySelector("#crop-height").value;
  }
  if (currentOperation === "image.compress") options.quality = document.querySelector("#quality").value;
  if (currentOperation === "image.crop" && ["JPEG", "WEBP"].includes(outputFormat.value)) {
    options.quality = document.querySelector("#quality").value;
  }
  if (currentOperation === "image.watermark") {
    options.kind = watermarkKind.value;
    options.position = document.querySelector("#watermark-position").value;
    options.opacity = document.querySelector("#watermark-opacity").value;
    if (options.kind === "text") options.text = watermarkText.value;
    if (imageWatermarkPreview) {
      const placement = imageWatermarkPreview.getPlacement();
      if (placement.customMoved) {
        options.x = placement.x;
        options.y = placement.y;
      }
      if (placement.scale !== 1) options.scale = placement.scale;
    }
  }
  if (currentOperation === "image.rotate") options.degrees = document.querySelector("#degrees").value;
  if (currentOperation === "pdf.rotate") {
    if (Object.keys(pdfPageRotations).length > 0) options.rotations = pdfPageRotations;
    else options.degrees = document.querySelector("#degrees").value;
  }
  if (currentOperation === "pdf.split") {
    options.ranges = rangesInput.value;
    const splitMode = document.querySelector('input[name="split-mode"]:checked')?.value || "ranges";
    if (splitMode !== "ranges") options.split_mode = splitMode;
  }
  if (currentOperation === "image.to_pdf") {
    options.page_size = document.querySelector("#image-pdf-page-size").value;
    options.orientation = document.querySelector("#image-pdf-orientation").value;
    options.margin = document.querySelector("#image-pdf-margin").value;
  }
  if (currentOperation === "image.editor") {
    options.text = document.querySelector("#editor-text").value;
    options.text_size = document.querySelector("#editor-text-size").value;
    options.text_position = document.querySelector("#editor-text-position").value;
    options.text_color = document.querySelector("#editor-text-color").value;
    options.opacity = document.querySelector("#editor-opacity").value;
    options.filter = document.querySelector("#editor-filter").value;
    options.frame = document.querySelector("#editor-frame").value;
    options.frame_width = document.querySelector("#editor-frame-width").value;
    options.frame_color = document.querySelector("#editor-frame-color").value;
    options.sticker = document.querySelector("#editor-sticker").value;
    options.sticker_position = document.querySelector("#editor-sticker-position").value;
    options.sticker_size = document.querySelector("#editor-sticker-size").value;
    options.sticker_color = document.querySelector("#editor-sticker-color").value;
  }
  body.append("operation", currentOperation);
  body.append("options", JSON.stringify(options));
  currentFiles.forEach((file) => body.append("files", file, file.name));
  if (["pdf.merge", "pdf.split"].includes(currentOperation)) {
    selectedName.querySelectorAll("[data-pdf-password-index]").forEach((input) => {
      body.append("pdf_passwords", input.value);
    });
  }
  if (currentOperation === "image.watermark" && watermarkKind.value === "image" && watermarkImage.files[0]) {
    const overlay = watermarkImage.files[0];
    body.append("watermark_image", overlay, overlay.name);
  }
  try {
    const response = await fetch("/api/jobs", { method: "POST", body });
    const payload = await response.json();
    if (!response.ok) {
      const error = new Error(payload.error?.code || "genericError");
      error.fileIndex = payload.error?.file_index;
      throw error;
    }
    selectedName.querySelectorAll("[data-pdf-password-index]").forEach((input) => {
      input.value = "";
      const file = currentFiles[Number(input.dataset.pdfPasswordIndex)];
      if (file) pdfPasswordByFile.set(file, "");
    });
    pollTimer = setInterval(() => pollJob(payload.status_url), 1000);
    await pollJob(payload.status_url);
  } catch (error) {
    showError(apiErrorKey(error.message), error.fileIndex);
  }
});

resetButton.addEventListener("click", () => {
  clearInterval(pollTimer);
  form.reset();
  fileInput.value = "";
  currentFiles.forEach((file) => pdfPasswordByFile.set(file, ""));
  selectedName.querySelectorAll("[data-pdf-password-index]").forEach((input) => { input.value = ""; });
  showFiles([]);
  jobStatus.hidden = true;
  currentStatusKey = null;
  currentErrorKey = null;
  currentResultPayload = null;
  jobResult.hidden = true;
  resetButton.hidden = true;
  jobSpinner.hidden = false;
  submitButton.disabled = false;
  clearError();
  if (nextToolsBar) { nextToolsBar.hidden = true; nextToolsBar.replaceChildren(); }
  if (window.ToolChaining) void window.ToolChaining.clearHandoff();
  updateFormatTarget();
  dropZone.scrollIntoView({ behavior: "smooth", block: "center" });
});

const requestedTool = new URLSearchParams(window.location.search).get("tool");
if (requestedTool && operationTitles[requestedTool]) selectTool(requestedTool);
else showToolChooser();
applyLanguage(currentLanguage);
if (window.ToolChaining) {
  void window.ToolChaining.consumeHandoff().then((handoffFile) => {
    if (handoffFile) showFiles([handoffFile]);
  });
}
