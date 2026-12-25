# Essentials walkthrough evidence

The English and Brazilian Portuguese captures show the actual Essentials
candidate at [7654b44](https://github.com/paladini/i-love-open-converter/commit/7654b4487021225a4b90dad20485d9d32a939dbc).
They demonstrate the Windows Docker installation on the project site.
The source ZIP includes both launchers. Docker Desktop with Linux containers
is required on Windows. The first build downloads dependencies.

The local image was built from that commit with `PROFILE=essentials`.
The test used a separate Compose project, a private image tag, port 18089
and `Start.cmd --no-browser` to let Playwright open Chromium after both
services passed their health checks. The launcher reported
`Ready at http://127.0.0.1:18089/`. A standard installation uses port 8080.

To refresh the captures, use a fresh local installation with default limits.
Set Chromium to 1300 × 900, scale factor 1, timezone UTC and choose each
language with the language selector. Use only these public sample files.

1. Capture the viewport after startup as `catalog`.
2. Increase the viewport height to 1330. Compress the project's
   `static/brand/mark.png`, uploaded as `heart.png`, leaving PNG selected.
   Download with the keyboard and verify the 462 × 394 dimensions. Capture
   the result panel with the preview visible as `compress`.
3. Merge two one-page PDFs named `01-Overview.pdf` and `02-Notes.pdf`.
   Each has its filename stem as the only text. Verify that the downloaded
   PDF contains those two pages in order. Capture the converter panel as
   `merge` with download focus and expiry visible.
4. Confirm early deletion in the same session. Capture the resulting
   status panel as `deleted`. The expiry dates are illustrative.
5. Repeat for both locales. Check that each crop avoids the sticky header.
   Rebuild the site with the [site instructions](../../../site/README.md)
   and test gallery navigation, focus and zoom on a narrow viewport.

The screenshots are direct browser captures. Sizes and savings are specific
to the sample. Retention and other policies can vary by installation.
