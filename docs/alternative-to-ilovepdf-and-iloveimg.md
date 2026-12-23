# Free self-hosted alternative to iLovePDF and iLoveIMG

I Love Open Converter is an independent, open-source web app for people who
want common PDF and image tools on a server they control. If you are looking
for an iLovePDF alternative or an iLoveIMG alternative that you can run with
Docker, it combines everyday tasks in one interface without sending files to
a third-party converter service.

## What it can do

- **PDFs:** merge, split, compress, rotate, organize, sign, run OCR, add page
  numbers, and convert documents to and from Office formats.
- **Images:** convert and compress common formats, resize and crop, edit,
  remove backgrounds, blur faces or plates, and create PDFs from scans.
- **Documents and web pages:** convert Office files to PDF, turn HTML pages
  into PDFs or images, and export PDFs to Markdown or spreadsheets.

The exact input and output formats depend on the selected tool. The
[supported formats and limits](../README.md#formats-and-limits) section lists
current details.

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
