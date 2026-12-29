# Free self-hosted alternative to iLovePDF and iLoveIMG

I Love Open Converter is an independent, open-source web app for people who
want common PDF and image tools on a server they control. If you are looking
for an iLovePDF alternative or an iLoveIMG alternative that you can run with
Docker, it combines everyday tasks in one interface without sending files to
a third-party converter service.

## What the full profile can do

- **PDFs:** merge, split, compress, rotate, organize, sign, run OCR, add page
  numbers, and convert documents to and from Office formats.
- **Images:** convert and compress common formats, resize and crop, edit,
  remove backgrounds, blur faces or plates, and create PDFs from scans.
- **Documents and web pages:** convert Office files to PDF, turn HTML pages
  into PDFs or images, and export PDFs to Markdown or spreadsheets.

The exact input and output formats depend on the selected tool. The
[supported formats and limits](../README.md#formats-and-limits) section lists
current details.

## Which profile covers your task?

The [iLoveIMG](https://www.iloveimg.com/) and [iLovePDF](https://www.ilovepdf.com/)
catalogs informed this task list in December 2026. We compared the
[documented full profile at v1.8.0](https://github.com/paladini/i-love-open-converter/blob/v1.8.0/README.md#formats-and-limits)
with the [Essentials candidate](https://github.com/paladini/i-love-open-converter/tree/7654b44).
We tested our own software only. A shared tool name says nothing about equal
output quality, file limits or support for specific formats.

| Task | Full v1.8.0 documentation | Essentials candidate |
| --- | --- | --- |
| Convert photos to JPG, crop, resize, rotate or watermark | Available | Available for common raster images. Select JPEG explicitly for JPG output. |
| Import HEIC, RAW, PSD or SVG, remove backgrounds or blur detected faces | Separate tools | Omitted |
| Merge, split, reorder, remove or extract PDF pages | Available | Use Organize for reordering and removal, Split for extraction. |
| Crop, number, watermark, edit, sign or protect PDFs | Includes selectable text editing and certificate signing | Add content or a visual signature. Existing text replacement and certificate signing are omitted. |
| Scan photos into PDFs, convert Office files or capture a web page | Available | Omitted |
| Run OCR, summarize, translate or export Markdown | Available | Omitted |

See the [profile guide](deployment-profiles.md) for optional models, URL access
and administrator restrictions. The catalog may contain fewer tools on your server.

### Repeat the candidate checks

We ran Chromium against the prepared Essentials package at `7654b44` in an
isolated Linux amd64 test container. The web service and worker processed real
jobs with synthetic files. These are fixture results, not measurements of the
published v1.8.0 images or a compatibility guarantee.

1. **Batch conversion.** Use five 80 px high RGB PNGs, widths 120 through
   124 px, filled with RGB (40, 120, 210). Name them `photo.png`, `photo-3.png`,
   `photo.png`, `PHOTO.png` and `photo-4.png`. Selecting JPEG produced five
   distinct ZIP entries in order with the original dimensions. A sampled pixel
   read (40, 120, 209), consistent with lossy encoding. The shortcut initially
   selected PNG ([#167](https://github.com/paladini/i-love-open-converter/issues/167)).
2. **Preview and reorder.** Create a three-page PDF with selectable labels A,
   B and C and a colored square at a different position on each page.
   All three thumbnails loaded after the [packaging fix](https://github.com/paladini/i-love-open-converter/pull/165).
   Use the keyboard to remove B and move A down. The output contained C then A.
   Extracted text and page pixels rendered with PyMuPDF matched the originals.
3. **Recover and continue.** Submit a text file named `broken.pdf` to Compress PDF.
   The app reported an invalid or password-protected file (HTTP 422). Remove it
   and choose the valid PDF on the same page. Compression preserved all three
   renders. Select Rotate PDF from the result and apply 90°. Page labels stayed
   in order and every page reported 90° rotation.

For a ZIP, download and extract the images before continuing
([#168](https://github.com/paladini/i-love-open-converter/issues/168)).
For photo-to-PDF export without the scanner, [build Essentials locally](deployment-profiles.md#build-essentials-locally).
The 1.9.0 Essentials image omits this tool.

## How this alternative works

| Question | I Love Open Converter |
| --- | --- |
| Where do I use it? | In a browser, after you run the app on a computer or server with Docker. |
| Where are files processed? | By the web app and worker on the server you choose. |
| What does it cost? | The software is free under AGPL-3.0. You provide and maintain the server; hosting can cost money. |
| Does it have accounts or cloud storage? | No built-in accounts or cloud storage. Keep it on a trusted network or add an authenticated proxy. |
| Does it replace every feature in other products? | No. Compare the supported workflows and formats with the tasks you need. |

This setup suits individuals or households who can run Docker on a trusted
computer or home server. A hosted service may be simpler if you do not want to
install or maintain software. This project does not include a public hosted
service, managed accounts, or cloud synchronization.

## Start using it

Follow the [Docker quick start](../README.md#quick-start-with-docker). The
default setup binds the unauthenticated app to the Docker host's loopback
address. Review [security guidance](../SECURITY.md) before making it available
to other devices or networks.

I Love Open Converter is an independent project and is not affiliated with,
endorsed by, or sponsored by iLovePDF or iLoveIMG.
