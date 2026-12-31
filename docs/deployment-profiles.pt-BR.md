# Compile e implante perfis de imagem

Os perfis de imagem permitem que o administrador escolha quais recursos do
produto e dependências serão instalados em uma imagem. O manifesto de
capacidades define as operações, grupos Python, pacotes nativos, modelos e
arquivos de cada pacote. O resolvedor calcula as dependências a partir desse
manifesto; ele não deduz o pacote pelo rótulo de uma ferramenta na interface.

Os serviços web e worker de conversão devem usar o mesmo perfil e a mesma tag
de imagem. O Compose lê um único valor de `IMAGE_TAG` para os dois serviços.
Cada imagem inclui seu próprio manifesto de capacidades, e o catálogo e a API
aceitam somente as operações incluídas nela.

## Comece pelo Essentials

Para uma instalação nova, copie [`.env.essentials`](../.env.essentials) para
`.env`. Se a tag for `local-essentials`, siga as instruções de compilação abaixo.
A partir da versão 1.9.0, os pacotes usam `<versão>-essentials`. Após
confirmar a publicação nos dois registros, execute `docker compose up -d`.
Os dois serviços usam a mesma imagem. No Windows, o atalho prepara o arquivo
em instalações novas e preserva o `.env` existente. Se encontrar apenas o
banco SQLite, mantém o perfil completo por compatibilidade.

As tags são `<versão>-essentials`, `<major>.<minor>-essentials` e `essentials`.
Prefira a versão exata para repetir a instalação. Os perfis `full` e `pdf`
podem acessar URLs públicas somente quando `ALLOW_URL_CAPTURE=1` é configurado no `.env` e o web é conectado ao arquivo de rede para URLs. Os atalhos selecionam esse arquivo quando a captura está ativa. Ao usar Compose diretamente, execute `docker compose -f compose.yaml -f compose.url-access.yaml up -d --wait`. Isso concede ao web acesso externo para buscar as páginas enviadas. Por padrão o web usa uma rede interna sem rota externa padrão, com um gateway para o tráfego de entrada. O gateway e o host são limites de confiança separados, e conectar outros serviços pode mudar o que o web alcança. O ZIP publicado da versão 1.9.1 usa a rede web direta anterior. Essa opção não existe no
Essentials nem no `images`. Dos quatro perfis padrão, só o Essentials dispensa
modelos treinados.

## Compile o Essentials localmente

Para converter arquivos sem modelos de IA, use o Docker com contêineres Linux.
A compilação baixa dependências. Execute na raiz de uma cópia nova do projeto

```sh
docker build --build-arg PROFILE=essentials -t ghcr.io/paladini/i-love-open-converter:local-essentials .
```

Defina `IMAGE_TAG=local-essentials` no arquivo `.env`, execute
`docker compose up -d --pull never` e acesse http://127.0.0.1:8080.
Mantenha o acesso local padrão. Para trocar uma instalação existente, siga
as instruções de migração abaixo. Este perfil não instala um firewall no
serviço web. A compilação local e o Essentials 1.9.1 incluem **JPG para PDF**.
O Essentials 1.9.0 não inclui esse recurso. Adicione fotos JPG ou PNG, organize as páginas, escolha
o tamanho e as margens e baixe um único PDF. Para habilitar apenas essa
ferramenta, defina `ALLOWED_OPERATIONS=image.to_pdf` nos dois serviços.
O Essentials exclui o digitalizador, captura de HTML
e URLs, remoção de fundo, formulários, OCR, resumos e tradução.

Por compatibilidade, selecionar `pdf-core` explicitamente no perfil `custom`
também ativa `pdf-forms` e instala OCR. Para editar formulários manualmente sem sugestões nem dependências de OCR, selecione `pdf-forms` diretamente no perfil personalizado. O Essentials usa o núcleo sem formulários.

## Escolha um perfil

| Perfil | O que inclui | Modelos e dados de idioma |
| --- | --- | --- |
| `essentials` | Para comprimir imagens, juntar e dividir PDFs. | Sem modelos ou dados de OCR. |
| `full` | Todas as operações implementadas atualmente para imagens, PDF, Office e HTML. É o perfil de compatibilidade e continua sendo o destino da tag `latest`. | Remoção de fundo, resumos de PDF, tradução entre inglês e português brasileiro e os dados de idioma necessários para o OCR incluído. |
| `images` | O conjunto completo de ferramentas de imagem, incluindo digitalização de imagens para PDF. A conversão de SVG inclui as dependências de renderização HTML; isso não habilita as operações separadas de HTML para PDF ou imagens. | O modelo U-2-Net usado na remoção de fundo. |
| `pdf` | Fluxos de trabalho com PDF e documentos, incluindo digitalização de imagens para PDF, conversão de Office para PDF e renderização de HTML. Inclui as dependências para OCR, resumos, tradução, PDF/A e assinaturas com certificado. | Dados de OCR em inglês e português, o modelo FLAN-T5 para resumos e os dois modelos de tradução Argos. |
| `custom` | Operações associadas aos pacotes de capacidades escolhidos explicitamente, além dos pacotes exigidos por suas dependências. | Somente os modelos e dados de idioma exigidos pelos pacotes selecionados e suas dependências. |

`essentials`, `full`, `images` e `pdf` são perfis canônicos. O perfil `custom` é uma
composição feita durante a compilação da imagem; ele não cria outro serviço ou
fila. Um pacote de dependência é instalado quando necessário, mas isso não
habilita automaticamente suas próprias operações. Por exemplo, selecionar
`pdf-office-export` inclui `document-runtime` e `pdf-core` como dependências e habilita as exportações para Word, PowerPoint e Excel. `pdf-markdown` e `pdf-office-export` não instalam OCR por padrão. Para manter exportações com OCR após recompilar, selecione também `pdf-ocr`. Conclua os trabalhos com OCR na fila e preserve os arquivos antes da atualização. O pacote Office ainda inclui OpenCV e seus classificadores.

As operações omitidas de um perfil não aparecem no catálogo e não são aceitas
pela API. Uma variável de ambiente em tempo de execução não adiciona uma
operação ausente nem remove pacotes da imagem. Escolha outra imagem de perfil
quando precisar alterar o conjunto de capacidades instaladas.

## Limite as ferramentas disponíveis aos usuários

Defina `ALLOWED_OPERATIONS` no arquivo `.env` do Compose para disponibilizar
somente as ferramentas necessárias. Para permitir redimensionar imagens e
juntar PDFs, por exemplo, use

```dotenv
ALLOWED_OPERATIONS=image.resize,pdf.merge
```

Use os identificadores exatos do [manifesto de operações](../src/i_love_open_converter/capabilities.json)
da sua versão, respeitando maiúsculas e minúsculas. Sem a variável ou com o
valor vazio, todas as operações instaladas no perfil ficam disponíveis.
O sistema ignora espaços em torno dos identificadores. Identificadores
desconhecidos, duplicados, itens vazios ou uma lista sem nenhuma operação
instalada impedem a inicialização. Operações conhecidas ausentes do perfil
continuam desativadas. A lista restringe os envios diretos, as prévias e as
sugestões de próximas ferramentas. Ela mantém os pacotes e as opções internas
das operações permitidas. Por exemplo, exclua `html.to_pdf` e `html.to_image`
da lista para desativar essas ferramentas. A captura por URL fica desativada por padrão. Se usar `ALLOW_URL_CAPTURE=1`, inclua o arquivo de rede para URLs descrito acima ao executar Compose diretamente. Não há painel público de configuração.

1. Aguarde a conclusão das tarefas pendentes e execute `docker compose stop`.
2. Edite o `.env` e execute `docker compose up -d --force-recreate`. Se a captura de URLs estiver ativa, inclua `-f compose.yaml -f compose.url-access.yaml`. O Compose
   usa a mesma configuração nos dois serviços e inicia o `web` primeiro.
3. Confira `docker compose ps`, abra o catálogo e teste uma ferramenta
   permitida. Se os conjuntos de operações efetivas divergirem, o `worker`
   para antes de assumir tarefas. Veja `docker compose logs worker` e alinhe
   as imagens e configurações dos dois serviços.

Quando as políticas coincidem, tarefas pendentes de operações desativadas
falham com `operation_unavailable`. O `worker` tenta apagar as cópias enviadas.
Resultados já prontos mantêm o prazo de retenção. Para reverter, restaure o
valor anterior ou deixe a variável vazia e recrie os dois serviços. Envie
novamente os arquivos das tarefas que falharam.

## Tamanhos medidos das imagens

O CI compila e testa cada perfil canônico em `linux/amd64` e `linux/arm64`.
A tabela mostra o tamanho do payload OCI comprimido em megabytes decimais:

| Perfil | `linux/amd64` | `linux/arm64` |
| --- | ---: | ---: |
| **essentials** | 108 MB | 107 MB |
| **full** | 1.063 MB | 997 MB |
| **images** | 407 MB | 375 MB |
| **pdf** | 867 MB | 809 MB |

Nesta medição do candidato à versão 1.9.0, o Essentials foi cerca de 89–90% menor que o Full.

Nessas compilações, o perfil `images` é cerca de 62% menor que `full`, e
`pdf` é cerca de 18–19% menor. Esses valores descrevem o payload comprimido
da imagem; não indicam tempo de inicialização, memória em execução ou uso
real de disco. Consulte a
[matriz de perfis](architecture/feature-profile-matrix.md) para ver os bytes
exatos e os detalhes da medição.

## Use uma imagem publicada

Use a tag exata do perfil informada na versão do projeto ou no registro de
contêineres. Defina `IMAGE_TAG` em `.env`; o Compose fornece essa mesma tag aos
serviços `web` e `worker`. Por exemplo, use a tag publicada para o perfil:

```dotenv
IMAGE_TAG=<tag-publicada-do-perfil>
```

Depois, baixe e inicie os serviços:

```sh
docker compose pull
docker compose up -d
docker compose ps
```

A tag de versão existente continua sendo a imagem de compatibilidade `full`, e
`latest` continua apontando para `full`. Não deduza a tag de um perfil pelo
número da versão; use as tags exatas listadas para aquela versão. Mantenha
`web` e `worker` na mesma tag de perfil.

Use uma tag de perfil com versão para implantações reproduzíveis. Por exemplo,
se a versão for `1.7.0`, defina `IMAGE_TAG=1.7.0-images` ou
`IMAGE_TAG=1.7.0-pdf`; a tag `1.7.0` sem sufixo seleciona `full`. As mesmas
tags de perfil ficam disponíveis no GHCR e no Docker Hub depois que a versão
for verificada nos dois registros.

Uma versão só está completa depois da publicação nos dois registros. Se o
workflow informar que a publicação no Docker Hub está pendente, use uma tag
já verificada no registro escolhido e aguarde a promoção restante antes de
considerar a versão disponível nos dois registros.

## Troque de perfil mantendo os dados

O arquivo Compose monta `./data` nos dois serviços. A mudança de perfil
seleciona outra tag de imagem, mas não altera essa pasta no host. Antes de
trocar:

1. Aguarde a conclusão dos jobs na fila. O perfil de destino precisa incluir
   todas as operações pendentes. Se o novo worker não oferecer a operação,
   o job falha com `operation_unavailable` e o sistema descarta os arquivos
   enviados. Guarde os originais até baixar os resultados.
2. Pare os serviços com `docker compose down` e faça uma cópia de segurança de
   `./data`, que contém o estado SQLite dos jobs e os arquivos armazenados.
3. Altere `IMAGE_TAG` em `.env`. Para uma imagem do registro, baixe a tag exata
   com `docker compose pull`; para uma imagem customizada compilada localmente,
   pule o download.
4. Inicie os serviços e confira a saúde deles com `docker compose ps`. Envie
   um job que use uma operação incluída no perfil escolhido.

Mantenha a mesma pasta `./data` ao trocar de perfil. A mudança de versão do
aplicativo é uma atualização separada: confira as notas da versão sobre o banco
antes de reutilizar os dados entre versões.

## Compile uma imagem customizada

Comece pelos nomes de pacotes de capacidades em
[`src/i_love_open_converter/capabilities.json`](../src/i_love_open_converter/capabilities.json).
Estes pacotes podem ser selecionados diretamente:

```text
html-render
image-background
image-heif
image-manual-privacy
image-psd
image-raster
image-raw
image-svg
image-to-pdf
office-import
pdf-core
pdf-forms
pdf-markdown
pdf-ocr
pdf-office-export
pdf-pdfa
pdf-signatures
pdf-summary
pdf-text-edit
pdf-translation
```

Selecione `image-manual-privacy` para desfocar regiões manualmente com Pillow.
A detecção automática de rostos e placas e o pacote `image-privacy` foram
removidos. Substitua `image-privacy` por `image-manual-privacy` na configuração
da imagem customizada antes de recompilar. Antes de atualizar, remova
`image.blur_faces` e `image.blur_plates` de `ALLOWED_OPERATIONS` no `.env`,
se estiverem presentes, e acrescente `image.blur_regions` se desejar o desfoque
manual. A inicialização rejeita IDs removidos para preservar a política definida.
Se nenhum ID restar, indique explicitamente as ferramentas desejadas, por
exemplo `ALLOWED_OPERATIONS=image.blur_regions`. Um valor vazio habilita todas
as ferramentas instaladas no perfil escolhido. Conclua os trabalhos pendentes e
faça backup dos arquivos antes de atualizar, pois trabalhos antigos de detecção
automática não poderão ser processados. Imagens versionadas anteriores continuam
disponíveis. Confira as regiões selecionadas antes de compartilhar.

O `document-runtime` é selecionado automaticamente quando um pacote escolhido
precisa dele; esse pacote não pode ser selecionado diretamente. O resolvedor
adiciona todas as dependências dos pacotes selecionados e valida a arquitetura
alvo e os grupos de dependências Python em relação à configuração do projeto.
Na compilação da imagem, os grupos escolhidos são instalados a partir do
`uv.lock` congelado.

Primeiro confira o plano e depois compile a mesma seleção. Este exemplo
habilita a exportação de PDF para Word, PowerPoint e Excel. Os pacotes
`pdf-core` é uma dependência, mas suas demais operações não são habilitadas. OCR não é incluído a menos que seja selecionado explicitamente.

```sh
uv run python scripts/feature_profiles.py plan \
  --profile custom \
  --packs pdf-office-export \
  --architecture linux/amd64

docker build --platform linux/amd64 \
  --build-arg PROFILE=custom \
  --build-arg FEATURE_PACKS=pdf-office-export \
  -t ghcr.io/paladini/i-love-open-converter:local-pdf-export .
```

Para usar essa imagem compilada localmente com o arquivo Compose fornecido,
defina `IMAGE_TAG=local-pdf-export` em `.env` e execute:

```sh
docker compose config
docker compose up -d
```

Confira a configuração renderizada do Compose para verificar se os dois
serviços usam `ghcr.io/paladini/i-love-open-converter:local-pdf-export`. Esses
comandos não publicam a imagem local. Não execute `docker compose pull` para
uma tag customizada local.

Para um perfil canônico, use `--build-arg PROFILE=images` ou
`--build-arg PROFILE=pdf` e omita `FEATURE_PACKS`. Para compilar para ARM64,
altere `--architecture` e `--platform` para `linux/arm64`. Nomes de pacote
desconhecidos, repetidos ou que só podem ser dependências são rejeitados antes
da montagem da imagem.

## Configure os serviços em execução

Edite o `.env` existente. `IMAGE_TAG` escolhe a imagem. As demais
opções listadas configuram o comportamento em tempo de execução:

| Configuração | O que controla |
| --- | --- |
| `APP_BIND_ADDRESS`, `APP_PORT` | Endereço e porta do serviço web no host. O endereço padrão é loopback. |
| `MAX_FILE_SIZE_MB`, `MAX_TOTAL_UPLOAD_MB`, `MAX_FILES_PER_JOB` | Limites de tamanho e quantidade de arquivos enviados. |
| `JOB_RETENTION_HOURS` | Por quanto tempo os jobs concluídos e seus arquivos são mantidos. |
| `WORKER_POLL_SECONDS` | Frequência com que o worker procura jobs na fila. |
| `PUID`, `PGID` | IDs de usuário e grupo usados pelos contêineres nos arquivos do volume de dados. |

Essas opções não alteram os pacotes, ferramentas nativas, modelos ou recursos
de produto incluídos na imagem escolhida. Modelos e outros recursos do perfil
são incluídos durante a compilação; em execução, o worker continua sem acesso à
rede.

Consulte o [README principal](../README.pt-BR.md) para ver a lista completa de
ferramentas e formatos, o armazenamento, a privacidade e os comandos de
solução de problemas.
