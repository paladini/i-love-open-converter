# Identidade visual · I Love Open Converter

## Conceito aprovado

O coração em degradê liga uma folha de documento a uma miniatura de foto por uma curva contínua. A curva une os dois formatos e dá movimento ao símbolo; os ícones fazem parte da forma, sem parecerem peças soltas.

A assinatura principal empilha o coração sobre **I Love Open / Converter** em azul-marinho, com tipografia pesada e arredondada. O cabeçalho do app usa uma adaptação horizontal compacta para caber junto da navegação.

O documento usa uma dobra de página e a fotografia usa uma moldura com paisagem. A curva conecta as duas imagens em um só gesto. Não acrescentar novas setas, ícones ou detalhes ao símbolo.

## Arquivos

- `src/i_love_open_converter/static/brand/mark.png` — recorte transparente do coração extraído da prancha original; usado no app e em composições sem título.
- `src/i_love_open_converter/static/brand/lockup.png` — recorte de 520 × 620 px da assinatura vertical original, com o fundo papel preservado.
- `src/i_love_open_converter/static/brand/wordmark-transparent.png` — wordmark recortado da tipografia da assinatura original.
- `src/i_love_open_converter/static/brand/exports/` — assinaturas horizontais (1080 × 360) e verticais (520 × 620), em versões transparentes e prontas sobre papel/azul-noite, além dos PNGs 16/32/48/64 px.
- `src/i_love_open_converter/static/brand/favicon.svg` e `favicon.ico` — favicons do app; `apple-touch-icon.png` e `site.webmanifest` conectam os ícones Apple Touch e Android de 192/512 px às páginas.
- `docs/brand/identity-preview.html` — prancha responsiva com demonstração, variações e paleta.
- `docs/brand/asset-kit.html` — catálogo visual com prévias e links para baixar os arquivos.
- `docs/brand/media/` — fundos originais sem texto e peças de divulgação em PNG.
- `docs/brand/media/campaign-en/` — fontes SVG em inglês, compostas com a marca aprovada e screenshots reais da interface. `docs/brand/render-campaign-en.ps1` exporta as quatro novas peças sem regenerar nem substituir os arquivos anteriores.
- `docs/brand/media/campaign-alt-en/` — duas direções em inglês, sem screenshot do produto e sem setas: `violet-editorial/` mostra a mesma página tipografada como entrada PDF e saída JPG; `violet-type/` usa o mesmo nome de arquivo com extensões diferentes. Cada direção inclui hero, Open Graph, quadrado e story em SVG, além de PNGs renderizados por `docs/brand/render-campaign-alternatives-en.ps1`.
- `docs/brand/build-assets.ps1` — gera as assinaturas compostas, os ícones e as peças a partir do símbolo, lockup e fundos que estão no repositório.

### Assinaturas e fundos

- Fundo claro: usar `logo-horizontal-light.png` ou `logo-stacked-transparent.png`; o wordmark fica azul-marinho. `logo-horizontal-paper.png` está pronto sobre papel quente.
- Fundo escuro: usar `logo-horizontal-dark.png` ou `logo-stacked-dark.png`; o wordmark fica branco. O símbolo mantém as cores originais. `logo-horizontal-midnight.png` e `logo-stacked-midnight.png` estão prontos sobre azul-noite.
- O lockup vertical `lockup.png` é o recorte original, incluindo o papel quente e a composição aprovada.
- `media/exports/` contém a capa ampla em inglês (1920 × 1080), Open Graph em inglês (1200 × 630), post quadrado em inglês (1080 × 1080) e story vertical em inglês (1080 × 1920).
- `media/background-light-master.png`, `background-dark-master.png` e `background-portrait-master.png` são fundos sem texto para novas peças. O coração e o wordmark não foram gerados nem redesenhados para esses fundos.
- Para regenerar os tamanhos e composições: `powershell -ExecutionPolicy Bypass -File docs/brand/build-assets.ps1`.

## Paleta

Os valores são os mesmos tokens OKLCH de `static/css/app.css`.

| Nome | Token | Uso |
| --- | --- | --- |
| Coral PDF | `--pdf-accent` · `oklch(58.5% 0.215 25)` | Ferramentas de PDF, ações e lado esquerdo do símbolo |
| Índigo imagem | `--img-accent` · `oklch(53.5% 0.21 266)` | Ferramentas de imagem e lado direito do símbolo |
| Papel quente | `--paper` · `oklch(97.6% 0.005 80)` | Fundo principal |
| Tinta azulada | `--ink` · `oklch(21% 0.032 265)` | Texto principal |

O coral e o índigo continuam separados nas áreas de produto que já os usam. O degradê fica reservado à assinatura, onde funciona como ponte entre PDF e imagem.

## Tipografia

Manter a família já usada na interface: **Plus Jakarta Sans**, com `Segoe UI` e sans-serif do sistema como alternativas. A assinatura usa peso 800 e o nome em duas linhas, como no lockup.

## Uso do símbolo

- Usar os recortes originais, sem redesenhar, inclinar, distorcer ou recolorir o coração, o documento, a foto ou a curva.
- Manter espaço livre ao redor equivalente a pelo menos um quarto da largura do símbolo.
- Preferir 42 px ou mais para o símbolo completo em telas; 32 px é o mínimo prático para o coração e os formatos continuarem reconhecíveis.
- O favicon SVG e as versões de 16/32 px usam uma silhueta vetorial derivada do contorno do coração original; os ícones de 48/64 px e os ícones móveis usam o símbolo completo.
- Usar a assinatura vertical `lockup.png` em materiais gráficos e espaços de apresentação sobre fundo papel. No cabeçalho, usar o símbolo transparente ao lado do nome em HTML para legibilidade, tradução e zoom.

## Tom visual

Claro, direto e acolhedor. Usar superfícies quentes, linhas discretas e cor de destaque com parcimônia. Nos exemplos de conversão, mostrar um arquivo de entrada e a saída correspondente. Tornar a relação clara pelo conteúdo repetido ou pelo nome do arquivo, sem usar setas decorativas.
