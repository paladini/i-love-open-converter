# Visual Identity · I Love Open Converter

## Approved concept

The heart gradient connects a document page to an image thumbnail with one continuous curve. That curve joins the two formats and gives the symbol motion; the icons belong to the shape and should not look like detached pieces.

The primary signature stacks the heart above **I Love Open / Converter** in navy, using a heavy, rounded typeface. The app header uses a compact horizontal version that fits beside navigation.

The document icon has a folded corner, and the photo icon has a landscape inside its frame. The curve connects both in one gesture. Do not add arrows, icons, or extra details to the symbol.

## Files

- `src/i_love_open_converter/static/brand/mark.png` — transparent crop of the heart taken from the original artwork; used in the app and in compositions without a wordmark.
- `src/i_love_open_converter/static/brand/lockup.png` — 520 × 620 px crop of the original vertical signature, with its paper background preserved.
- `src/i_love_open_converter/static/brand/wordmark-transparent.png` — wordmark cropped from the original signature lettering.
- `src/i_love_open_converter/static/brand/exports/` — horizontal signatures (1080 × 360) and vertical signatures (520 × 620), in transparent versions and versions ready for paper or midnight-blue backgrounds, plus 16/32/48/64 px PNGs.
- `src/i_love_open_converter/static/brand/favicon.svg` and `favicon.ico` — app favicons; `apple-touch-icon.png` and `site.webmanifest` connect Apple Touch and Android/PWA icons at 192/512 px to the pages.
- `docs/brand/identity-preview.html` — responsive brand board with demonstrations, variations, and palette.
- `docs/brand/asset-kit.html` — visual catalog with previews and download links.
- `docs/brand/media/` — original backgrounds without text and promotional graphics.
- `docs/brand/media/campaign-en/` — English SVG sources using the approved brand and real interface screenshots. `docs/brand/render-campaign-en.ps1` exports the four campaign formats without regenerating or replacing earlier files.
- `docs/brand/media/campaign-alt-en/` — three English campaign directions built around short, product-led headlines and centered crops of real app screenshots: `toolkit/`, `actions/`, and `one-place/`. Each has hero, Open Graph, square, and story versions in SVG and PNG. `headline-options.svg` and its PNG export collect twelve headline ideas and six supporting lines. Regenerate these assets with `docs/brand/render-campaign-alternatives-en.ps1`.
- `docs/brand/build-assets.ps1` — generates composite signatures, icons, and artwork from the symbol, lockup, and backgrounds in the repository.

### Signatures and backgrounds

- Light backgrounds: use `logo-horizontal-light.png` or `logo-stacked-transparent.png`; the wordmark is navy. `logo-horizontal-paper.png` is ready on warm paper.
- Dark backgrounds: use `logo-horizontal-dark.png` or `logo-stacked-dark.png`; the wordmark is white. The symbol keeps its original colors. `logo-horizontal-midnight.png` and `logo-stacked-midnight.png` are ready on midnight blue.
- The vertical `lockup.png` is the original crop, including its warm paper background and approved composition.
- `media/exports/` contains the English wide cover (1920 × 1080), Open Graph image (1200 × 630), square social post (1080 × 1080), and vertical story (1080 × 1920).
- `media/background-light-master.png`, `background-dark-master.png`, and `background-portrait-master.png` are backgrounds without text for new graphics. The heart and wordmark were not generated or redrawn for these backgrounds.
- To regenerate the brand sizes and compositions: `powershell -ExecutionPolicy Bypass -File docs/brand/build-assets.ps1`.

## Palette

Values match the OKLCH tokens in `static/css/app.css`.

| Name | Token | Use |
| --- | --- | --- |
| PDF coral | `--pdf-accent` · `oklch(58.5% 0.215 25)` | PDF tools, actions, and the left side of the symbol |
| Image indigo | `--img-accent` · `oklch(53.5% 0.21 266)` | Image tools and the right side of the symbol |
| Warm paper | `--paper` · `oklch(97.6% 0.005 80)` | Main background |
| Blue ink | `--ink` · `oklch(21% 0.032 265)` | Main text |

Coral and indigo remain separate in product areas that already use them. Reserve the gradient for the signature, where it bridges PDF and image tools.

## Typography and copy

Keep the type family used by the interface: **Plus Jakarta Sans**, with `Segoe UI` and the system sans-serif as fallbacks. The signature uses weight 800 and a two-line name, matching the approved lockup.

Campaign graphics use plain English, one clear headline, and at most one short supporting line. Lead with the task or the product, then state a concrete benefit. Prefer words people understand at thumbnail size. Do not use pill-shaped proof points or button-like labels as decorative copy.

## Symbol use

- Use the original crops. Do not redraw, tilt, distort, or recolor the heart, document, photo, or connecting curve.
- Leave clear space around the symbol equal to at least one quarter of its width.
- Prefer 42 px or larger for the full symbol on screens; 32 px is the practical minimum for the heart and formats to remain recognizable.
- The SVG favicon and 16/32 px versions use a vector silhouette derived from the original heart outline; 48/64 px and mobile icons use the full symbol.
- Use the vertical `lockup.png` on warm paper for presentations. In the app header, use the transparent symbol beside the name in HTML for legibility, translation, and zoom.

## Visual tone

Keep the graphics bright, direct, and welcoming. Use warm surfaces, quiet rules, and accent color sparingly. Prefer real interface screenshots and deliberate crops that center the relevant tool or result. When illustrating a conversion, show one believable input and its corresponding output. Keep the file count and relationship obvious, and avoid decorative arrows or invented objects.
