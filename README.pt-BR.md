<h1 align="center">I Love Open Converter</h1>

<p align="center">
  <img
    src="docs/brand/media/exports/cover-wide-en.png"
    alt="Logo do I Love Open Converter com o lema: Seus arquivos. Seu servidor."
    width="100%">
</p>

<p align="center">
  <strong>Procurando uma alternativa ao iLovePDF ou ao iLoveIMG? O I Love Open
  Converter é um app web gratuito e de código aberto que você executa no seu
  próprio servidor.</strong><br>
  Converta, comprima, edite e organize PDFs e imagens em um único app web.
  Instale com Docker e processe os arquivos no seu servidor.
</p>

<p align="center">
  <a href="https://paladini.io/i-love-open-converter/pt-br.html">Conheça o projeto</a> ·
  <a href="README.md">English</a> ·
  <a href="#início-rápido-com-docker">Início rápido</a> ·
  <a href="docs/alternative-to-ilovepdf-and-iloveimg.pt-BR.md">Guia de alternativa</a> ·
  <a href="https://github.com/paladini/i-love-open-converter/releases">Versões</a> ·
  <a href="https://github.com/paladini/i-love-open-converter/pkgs/container/i-love-open-converter">Imagem de contêiner</a> ·
  <a href="CONTRIBUTING.md">Como contribuir</a> ·
  <a href="SUPPORT.md">Suporte</a> ·
  <a href="SECURITY.md">Segurança</a> ·
  <a href="CHANGELOG.md">Histórico de alterações</a>
</p>

<p align="center">
  <a href="https://github.com/paladini/i-love-open-converter/releases/latest"><img alt="Última versão" src="https://img.shields.io/github/v/release/paladini/i-love-open-converter?display_name=tag"></a>
  <a href="LICENSE"><img alt="Licença AGPL-3.0" src="https://img.shields.io/github/license/paladini/i-love-open-converter"></a>
  <a href="https://github.com/paladini/i-love-open-converter/pkgs/container/i-love-open-converter"><img alt="Imagem de contêiner no GHCR" src="https://img.shields.io/badge/container-GHCR-2496ED?logo=github"></a>
</p>

<p align="center">
  <img src="docs/screenshots/image-compress-result.jpg" alt="Resultado da compressão de uma paisagem sintética: conversão para JPG e redução de 86 por cento" width="49%">
  <img src="docs/screenshots/pdf-page-numbers-result.jpg" alt="Opções de numeração de páginas de PDF e resultado com o arquivo numbered.pdf" width="49%">
</p>

## Alternativa gratuita ao iLovePDF e ao iLoveIMG, no seu servidor

Para quem busca uma alternativa ao iLovePDF ou ao iLoveIMG, este projeto reúne
ferramentas comuns de PDF e imagem em um app web executado com Docker em um
servidor sob seu controle. Os arquivos são processados nesse servidor. O
software é gratuito e licenciado sob AGPL-3.0; não há assinatura nem cobrança
por arquivo, mas o servidor é fornecido, protegido e mantido por você e pode
ter custos de hospedagem.

Este projeto é um app auto-hospedado, não um conversor público hospedado por
terceiros. Ele não tem contas integradas: mantenha o serviço em uma rede
confiável ou use um proxy autenticado. O
[guia da alternativa](docs/alternative-to-ilovepdf-and-iloveimg.pt-BR.md)
detalha os fluxos disponíveis e os compromissos de implantação. Este projeto
independente não tem afiliação com iLovePDF ou iLoveIMG.

## Recursos

- **PDFs:** mesclar, dividir, comprimir, girar, organizar, editar, assinar,
  aplicar OCR, resumir, traduzir, comparar, ocultar e converter documentos.
- **Imagens:** converter, comprimir, redimensionar, recortar, editar, aplicar
  marcas d’água, remover fundos, desfocar regiões manualmente e criar PDFs a
  partir de páginas digitalizadas.
- **Documentos e páginas web:** converter arquivos Office, transformar páginas
  HTML em PDFs ou imagens e exportar PDFs para Markdown ou planilhas.
- **Fluxos guiados:** encontre ferramentas pelos atalhos de tarefas ou pela
  busca e passe resultados compatíveis entre ferramentas no mesmo navegador.
- **Numeração de páginas:** numere tudo ou um intervalo, pule as páginas
  iniciais e alterne a posição em páginas espelhadas.

Os formatos dependem da ferramenta escolhida. O processamento fica no seu
servidor; o modelo de resumo de PDF é executado localmente.

<details>
<summary>Perfis Docker e tamanhos de imagem</summary>

Comece pelo `essentials` para conversões sem modelos de IA. Escolha `full` para usar todas as ferramentas, `images` para o conjunto
completo de ferramentas de imagem, `pdf` para fluxos de trabalho com PDF e
documentos ou compile `custom` com pacotes de capacidades selecionados. O
[guia de perfis de implantação](docs/deployment-profiles.pt-BR.md) explica o
que cada perfil inclui e como usá-lo com o Compose.

Os quatro perfis canônicos são compilados e testados em `linux/amd64` e
`linux/arm64`. Estes tamanhos medidos pelo CI correspondem ao payload OCI
comprimido em megabytes decimais:

| Perfil | `linux/amd64` | `linux/arm64` |
| --- | ---: | ---: |
| **essentials** | 108 MB | 107 MB |
| **full** | 1.063 MB | 997 MB |
| **images** | 407 MB | 375 MB |
| **pdf** | 867 MB | 809 MB |

Nesta medição do candidato à versão 1.9.0, o Essentials foi cerca de 89–90% menor que o Full.

Nessas compilações, `images` é cerca de 62% menor que `full`; `pdf` é cerca
de 18–19% menor. Consulte a
[matriz de perfis](docs/architecture/feature-profile-matrix.md) para ver os
bytes exatos e o método de medição.
</details>

<details>
<summary>Formatos e limites disponíveis</summary>

### Formatos e limites

| Entrada | Operação | Saída |
| --- | --- | --- |
| JPEG, PNG, GIF estático, WebP, BMP, TIFF | Conversão genérica de imagens | JPEG, PNG, WebP ou GIF estático de um quadro por entrada |
| JPEG (`.jpg`, `.jpeg`) | Converter para PNG ou criar GIF animado com JPEGs na ordem escolhida | PNG ou GIF animado |
| SVG (`.svg`) | Converter SVG estático localmente | JPEG, PNG ou WebP |
| PSD (`.psd`) | Converter imagem achatada localmente | JPEG, PNG ou WebP |
| HEIC, HEIF, HIF | Converter uma imagem estática localmente | JPEG |
| RAW de câmera (.3fr, .ari, .arw, .bay, .cap, .cr2, .cr3, .crw, .dcr, .dcs, .dng, .drf, .eip, .erf, .fff, .gpr, .iiq, .k25, .kdc, .mdc, .mef, .mos, .mrw, .nef, .nrw, .orf, .pef, .ptx, .raf, .raw, .rw2, .rwl, .sr2, .srf, .srw) | Revelar localmente; suporte varia conforme a câmera | JPEG; até 100 MiB por arquivo |
| PDF sem criptografia; PDF protegido por senha para mesclar, dividir ou organizar | Mesclar, dividir e organizar (informe a senha de cada arquivo protegido); adicionar conteúdo ou editar texto selecionável, proteger, aplicar OCR, traduzir, reparar, comparar e ocultar conteúdo exigem arquivos sem criptografia | PDF |
| PDF com texto selecionável | Converter para documentos Office editáveis | DOCX, PPTX ou XLSX |
| PDF digitalizado (até 20 páginas) | OCR local opcional para Word, Excel, Markdown, resumo ou tradução | DOCX, XLSX, ZIP, TXT ou PDF; a precisão do OCR varia |
| PDF | Exportar para Markdown ou extrair imagens incorporadas | Arquivo ZIP |
| Word, PowerPoint, Excel | Converter para PDF | PDF |
| HTML (`.html`, `.htm`) ou URL pública quando habilitada | HTML para PDF | PDF |
| HTML (`.html`, `.htm`) ou URL pública quando habilitada | HTML para imagens | Arquivo ZIP |
| JPEG, PNG, WebP, BMP, TIFF | Digitalizar para PDF com recorte, rotação e prévia por página em cores, tons de cinza ou preto e branco; páginas A4, Carta (Letter) ou com dimensões da imagem; orientação automática, retrato ou paisagem; margens padrão ou sem margens | PDF; até 40 megapixels e 16.000 pixels por lado |

Limites por job: 100 MB por arquivo, 500 MB por requisição, 10 arquivos e retenção por 24 horas.
As senhas para mesclar, dividir e organizar PDFs são verificadas antes do processamento e enviadas uma vez ao worker por um broker local em memória, com validade curta. Elas não são armazenadas nos metadados dos jobs, em arquivos ou nos logs. Se o serviço reiniciar antes do processamento, envie novamente os arquivos e as senhas.
</details>

## Início rápido com Docker

Nas versões do pacote que incluem `Update.cmd`, usuários de Windows podem preparar uma cópia atualizada em uma nova pasta. Conclua os trabalhos pendentes e guarde a pasta antiga como backup. O atualizador baixa a versão solicitada e os checksums do GitHub, para os serviços antigos, copia `.env` e `data/` e altera somente a versão fixada da imagem na nova cópia. O checksum detecta alterações no download, mas vem da mesma fonte que o ZIP. Antes de continuar, pare os outros contêineres, processos WSL, programas e sincronizadores que possam escrever na pasta antiga e mantenha-os parados até o fim da cópia. O atualizador não impede novas escritas. Se houver escrita durante a cópia, descarte a nova cópia e tente novamente. Não execute as duas cópias ao mesmo tempo. Se a nova cópia falhar, pare-a e inicie a pasta antiga. Resultados criados após a cópia não estarão na pasta antiga. No Linux e macOS, siga as orientações manuais de atualização e restauração do guia de implantação.

**Comece pelo Essentials** para converter e comprimir imagens, reunir fotos em PDF, desfocar áreas selecionadas, mesclar, dividir e editar PDFs. Ele não inclui modelos de IA, OCR, digitalizador ou captura de URLs. O perfil opcional `images` inclui um modelo para remover fundos. Os perfis `pdf` e `full` incluem OCR e modelos de resumo e tradução. A captura de URLs fica desativada por padrão e exige a ativação explícita de rede descrita abaixo. O `full` também inclui remoção de fundos. [Compare perfis e planeje a atualização](docs/deployment-profiles.pt-BR.md).


Novas instalações usam `.env.essentials`. O primeiro uso requer internet para baixar as imagens do aplicativo e do gateway ou, em cópias com `local-essentials`, baixar dependências e compilar o aplicativo. Em instalações existentes, aguarde o fim dos trabalhos na fila antes de trocar o perfil. As versões sem sufixo, `latest` e `.env.example` continuam usando `full`.

O ZIP publicado da versão 1.9.1 usa a porta web direta da versão anterior. Este Compose exige uma imagem com suporte ao gateway. Valores IMAGE_TAG da versão 1.9.1 não iniciarão. Em uma cópia do código, use IMAGE_TAG=local-essentials para compilar a imagem correspondente ou escolha uma versão posterior quando estiver disponível. As instruções de gateway e rede abaixo valem para esta cópia do código e para versões futuras que as incluam.

### Windows sem Git

1. Inicie o Docker Desktop no modo de contêineres Linux. Baixe o [ZIP de início rápido da versão 1.9.1](https://github.com/paladini/i-love-open-converter/releases/download/v1.9.1/i-love-open-converter-1.9.1-quick-start.zip). Extraia a pasta completa, inclusive os arquivos ocultos, em um local privado com permissão de escrita e sem sincronização na nuvem. Para outras versões, consulte a [página de versões](https://github.com/paladini/i-love-open-converter/releases) e procure o ZIP de início rápido ou use o código-fonte se ele incluir os atalhos.
2. Clique duas vezes em **Start.cmd**. O navegador abre quando o aplicativo e o worker estiverem prontos.
3. Ao terminar, clique duas vezes em **Stop.cmd**. Fechar o navegador mantém os serviços ativos. A parada preserva `data` e `.env`.

Os atalhos usam o contexto `desktop-linux` do Docker Desktop e limitam o acesso a `127.0.0.1`. Use uma pasta exclusiva para esta instalação. Se a porta estiver ocupada, altere `APP_PORT` no `.env` e inicie novamente. O atalho preserva as configurações existentes. Para ativar todas as ferramentas antes do primeiro uso, execute `Copy-Item .env.example .env`.

### Terminal (Linux, macOS ou WSL)

Na pasta extraída da versão, execute `sh converter.sh`. Ele inicia o Docker Compose com acesso local e abre o navegador quando os serviços estiverem prontos. Use `sh converter.sh stop` para parar os serviços mantendo seus arquivos. Use um socket Docker local e seu usuário comum. O arquivo `.env` existente é preservado. Em servidores sem navegador, defina `ILOC_NO_BROWSER=1`.

Requisitos: Docker Engine e Docker Compose v2.

```sh
git clone https://github.com/paladini/i-love-open-converter.git &&
cd i-love-open-converter &&
cp .env.essentials .env &&
sed -i.bak "s/^IMAGE_TAG=.*/IMAGE_TAG=local-essentials/" .env &&
docker build --build-arg PROFILE=essentials -t ghcr.io/paladini/i-love-open-converter:local-essentials . &&
mkdir -p data &&
docker compose up -d --wait
```

Abra <http://127.0.0.1:8080>. Por padrão, o Compose vincula o gateway, que não tem autenticação, ao endereço de loopback do host Docker. O aplicativo web usa uma rede interna do Docker sem rota externa padrão, e o worker não usa rede. O gateway participa das duas redes e encaminha apenas ao serviço web. Esses limites não isolam seu computador nem o navegador, e contêineres ou serviços locais conectados podem continuar acessíveis. Os dados ficam em `./data`.

Para usar a captura opcional de URLs nos perfis Full ou PDF, defina `ALLOW_URL_CAPTURE=1` no `.env`. Os atalhos detectam a configuração e conectam o web a uma rede com acesso externo. Ao usar Compose diretamente, execute `docker compose -f compose.yaml -f compose.url-access.yaml up -d --wait`. Usar apenas o arquivo base com captura ativa impede a inicialização e mostra uma mensagem. A imagem do gateway precisa ser baixada uma vez. Reinícios com a imagem em cache dispensam novo download.

Para um proxy reverso TLS confiável, inicie com `docker compose -f compose.yaml -f compose.https-proxy.yaml up -d --wait`. Restrinja o gateway para que apenas esse proxy TLS possa acessá-lo. O gateway sobrescreve os cabeçalhos de protocolo; o serviço web confia apenas no endereço do gateway Docker para esse cabeçalho. O atalho local HTTP usa cookies HTTP e não seleciona esse arquivo adicional.

Para acessar pela rede local confiável, defina `APP_BIND_ADDRESS` no arquivo `.env` com um endereço privado específico do host Docker, por exemplo `APP_BIND_ADDRESS=192.168.1.20`, e restrinja o acesso pelo firewall do host. Um proxy reverso executado no host Docker pode usar `http://127.0.0.1:8080`. Um proxy em contêiner conectado à rede de entrada do Compose pode usar `http://gateway:8080`; um conectado explicitamente à rede privada pode usar `http://web:8080`. Conectar outros contêineres altera o limite de privacidade. Para um proxy em outro host, vincule o serviço ao endereço privado do host Docker e permita no firewall somente o proxy. Evite `0.0.0.0`, a menos que queira expor o serviço por todas as interfaces. Versões do Docker Engine anteriores à 28.0.0 têm uma ressalva documentada para acesso de hosts na mesma rede de camada 2 a portas publicadas em localhost; consulte [SECURITY.md](SECURITY.md).

O app avisa quando o worker de conversão está indisponível; os jobs que aguardam na fila são mantidos neste servidor e começam quando ele retorna. Confira a saúde do worker no Compose com `docker compose ps worker` ou consulte `http://127.0.0.1:8080/api/worker-status`. O endpoint web `/healthz` verifica separadamente a disponibilidade do app e do banco.

## Limites e privacidade

- Padrões: 100 MB por arquivo, 500 MB por requisição, 10 arquivos por job e retenção de 24 horas. Altere em `.env`.
- Com `ALLOW_URL_CAPTURE=1` e o arquivo de rede para URLs ativo, o serviço web acessa recursos HTTP(S) públicos com limites; JavaScript e páginas autenticadas não são suportados. O worker processa arquivos offline.
- O PDF oferece marcas visuais e assinaturas digitais com certificado PKCS#12. O verificador informa integridade criptográfica, alterações detectáveis e uma análise local da política de certificação, que pode divergir entre validadores. Ele não avalia confiança do certificado, revogação ou horário confiável. Marcas visuais são apenas aparência. Confira ocultações e resumos antes de compartilhar.
- O app não inclui contas, analytics ou telemetria. Mantenha-o em rede confiável ou atrás de um proxy autenticado.

Use `docker compose ps`, `docker compose logs -f web worker` e `docker compose down` para conferir, investigar e parar os serviços sem apagar os arquivos. Os logs de acesso e erro do gateway ficam desativados para não guardar links dos jobs. Use `docker compose ps gateway` para verificar sua saúde e consulte os logs de web e worker para erros da aplicação.

<details>
<summary>Padrões de configuração</summary>

Deixe `ALLOWED_OPERATIONS` em branco para permitir todas as ferramentas instaladas. Use `ALLOWED_OPERATIONS=image.resize,pdf.merge` para oferecer apenas essas duas ferramentas.

| Configuração | Padrão |
| --- | --- |
| `APP_BIND_ADDRESS` | `127.0.0.1` |
| `APP_PORT` | `8080` |
| `IMAGE_TAG` | `1.9.1` |
| `ALLOWED_OPERATIONS` | |
| `ALLOW_URL_CAPTURE` | `0` |
| `MAX_FILE_SIZE_MB` | `100` |
| `MAX_TOTAL_UPLOAD_MB` | `500` |
| `MAX_FILES_PER_JOB` | `10` |
| `JOB_RETENTION_HOURS` | `24` |
| `WORKER_POLL_SECONDS` | `1` |
| `PUID` | `1000` |
| `PGID` | `1000` |

A tabela mostra os padrões do Compose em [`.env.example`](.env.example).
O início rápido usa [`.env.essentials`](.env.essentials). Edite o arquivo `.env` existente.
`IMAGE_TAG` escolhe a mesma imagem para os serviços web e worker; as demais
opções configuram limites e comportamento em tempo de execução. Consulte o
[guia de perfis de implantação](docs/deployment-profiles.pt-BR.md) para
escolher ou compilar outro perfil.
</details>

## Desenvolvimento

Requisitos: Python 3.14 e [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-groups
uv run playwright install chromium
uv run uvicorn i_love_open_converter.main:app --app-dir src --reload
```

Consulte [CONTRIBUTING.md](CONTRIBUTING.md). Licenciado sob [AGPL-3.0](LICENSE).
