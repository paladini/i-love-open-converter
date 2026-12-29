# Alternativa gratuita ao iLovePDF e ao iLoveIMG, hospedada no seu servidor

O I Love Open Converter é um app web independente e de código aberto para
quem quer ferramentas comuns de PDF e imagem em um servidor sob seu controle.
Se você procura uma alternativa ao iLovePDF ou ao iLoveIMG que possa executar
com Docker, o app reúne tarefas do dia a dia sem enviar os arquivos para um
serviço conversor de terceiros.

## O que o perfil completo faz

- **PDFs:** mesclar, dividir, comprimir, girar, organizar, assinar, aplicar
  OCR, numerar páginas e converter documentos para ou a partir de formatos
  Office.
- **Imagens:** converter e comprimir formatos comuns, redimensionar e
  recortar, editar, remover fundos, desfocar rostos ou placas e criar PDFs a
  partir de digitalizações.
- **Documentos e páginas web:** converter arquivos Office para PDF,
  transformar páginas HTML em PDFs ou imagens e exportar PDFs para Markdown
  ou planilhas.

Os formatos de entrada e saída variam conforme a ferramenta. A seção de
[formatos e limites disponíveis](../README.pt-BR.md#formatos-e-limites)
mostra os detalhes atuais.

## Qual perfil atende à sua tarefa?

Os catálogos do [iLoveIMG](https://www.iloveimg.com/) e do
[iLovePDF](https://www.ilovepdf.com/) orientaram a seleção de tarefas em
dezembro de 2026. Comparamos a [documentação do perfil completo na v1.8.0](https://github.com/paladini/i-love-open-converter/blob/v1.8.0/README.pt-BR.md#formatos-e-limites)
com o [candidato do Essentials](https://github.com/paladini/i-love-open-converter/tree/7654b44).
Testamos apenas o nosso software. Ferramentas com nomes semelhantes podem
diferir em qualidade, limites e formatos compatíveis.

| Tarefa | Documentação do perfil completo v1.8.0 | Candidato do Essentials |
| --- | --- | --- |
| Converter fotos para JPG, recortar, redimensionar, girar ou aplicar marca d’água | Disponível | Disponível para formatos comuns de imagem rasterizada. Selecione JPEG para gerar JPG. |
| Importar HEIC, RAW, PSD ou SVG, remover fundos ou desfocar rostos detectados | Ferramentas específicas | Ausente |
| Juntar, dividir, reordenar, remover ou extrair páginas de PDFs | Disponível | Use Organizar para reordenar e remover páginas e Dividir para extraí-las. |
| Recortar, numerar, aplicar marca d’água, editar, assinar ou proteger PDFs | Inclui edição de texto selecionável e assinatura com certificado | Permite adicionar conteúdo ou assinatura visual. Não permite substituir texto existente nem assinar com certificado. |
| Digitalizar fotos em PDF, converter arquivos do Office ou capturar uma página web | Disponível | Ausente |
| Aplicar OCR, resumir, traduzir ou exportar Markdown | Disponível | Ausente |

Consulte o [guia de perfis](deployment-profiles.pt-BR.md) para entender
modelos opcionais, acesso a URLs e restrições administrativas. O catálogo
do seu servidor pode ter menos ferramentas.

### Como repetir os testes do candidato

Usamos o Chromium com o pacote Essentials preparado no commit `7654b44`
em um contêiner de teste Linux amd64 isolado. O servidor web e o worker
processaram tarefas reais com arquivos sintéticos. Os resultados valem para
essas amostras. Não medimos as imagens publicadas da v1.8.0.

1. **Conversão em lote.** Use cinco PNGs RGB de 80 px de altura, larguras
   de 120 a 124 px e cor RGB (40, 120, 210). Nomeie os arquivos `photo.png`,
   `photo-3.png`, `photo.png`, `PHOTO.png` e `photo-4.png`. Ao selecionar JPEG,
   obtivemos cinco arquivos distintos no ZIP, na ordem e nas dimensões
   originais. Um pixel medido apresentou (40, 120, 209), variação compatível
   com a compressão com perdas. O atalho começou com PNG selecionado
   ([#167](https://github.com/paladini/i-love-open-converter/issues/167)).
2. **Prévia e ordem.** Crie um PDF de três páginas com os textos selecionáveis
   A, B e C e um quadrado colorido em posições diferentes em cada página.
   As três miniaturas carregaram após a [correção do pacote](https://github.com/paladini/i-love-open-converter/pull/165).
   Pelo teclado, remova B e mova A para baixo. O resultado trouxe C e A, nessa
   ordem. O texto extraído e os pixels renderizados pelo PyMuPDF coincidiram
   com os originais.
3. **Correção de erro e próxima tarefa.** Envie um arquivo de texto chamado
   `broken.pdf` à ferramenta de compressão. O app indicou arquivo inválido
   ou protegido por senha (HTTP 422). Remova-o e escolha o PDF válido na mesma
   página. A compressão preservou as três páginas renderizadas. A partir do
   resultado, escolha Girar PDF e aplique 90°. Os textos mantiveram a ordem
   e todas as páginas registraram rotação de 90°.

Para continuar com um ZIP, baixe e extraia as imagens primeiro
([#168](https://github.com/paladini/i-love-open-converter/issues/168)).
Para converter fotos em PDF sem o digitalizador, [compile o Essentials localmente](deployment-profiles.pt-BR.md).
O Essentials 1.9.0 não inclui essa ferramenta.

## Como essa alternativa funciona

| Pergunta | I Love Open Converter |
| --- | --- |
| Onde uso o app? | No navegador, depois de executá-lo com Docker em um computador ou servidor. |
| Onde os arquivos são processados? | Pelo app web e pelo worker no servidor escolhido por você. |
| Quanto custa? | O software é gratuito e licenciado sob AGPL-3.0. Você fornece e mantém o servidor; a hospedagem pode ter custos. |
| Há contas ou armazenamento na nuvem? | Não há contas nem armazenamento na nuvem integrados. Mantenha o app em uma rede confiável ou adicione um proxy autenticado. |
| Substitui todos os recursos de outros produtos? | Não. Compare os fluxos e formatos disponíveis com as tarefas de que precisa. |

A implantação pode atender pessoas ou famílias que consigam executar Docker
em um computador confiável ou servidor doméstico. Um serviço hospedado pode
ser mais simples para quem não quer instalar ou manter software. O projeto
não oferece um serviço público hospedado, contas gerenciadas nem sincronização
na nuvem.

## Como começar

Siga o [início rápido com Docker](../README.pt-BR.md#início-rápido-com-docker).
Por padrão, o app sem autenticação fica vinculado ao loopback do host Docker.
Consulte as [orientações de segurança](../SECURITY.md) antes de disponibilizá-lo
para outros dispositivos ou redes.

O I Love Open Converter é um projeto independente, sem afiliação, endosso ou
patrocínio do iLovePDF ou do iLoveIMG.
