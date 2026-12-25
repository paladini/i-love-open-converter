# Product site

Run these commands at the repository root with Python 3.10 or newer.
Use an empty output directory outside the repository.

```sh
python site/build.py ../iloc-pages-preview
python -m http.server 8081 --bind 127.0.0.1 --directory ../iloc-pages-preview
```

Visit http://127.0.0.1:8081/ and switch languages. Check both locales at
320 px and desktop width. Tab through links, use the arrow keys to change
screenshots and expand the Docker instructions with Enter. No script, third-party
request, cookie or local storage is needed. The app runs separately.

The build copies only selected public assets. Text in `copy.json` uses
English first and Brazilian Portuguese second. The Latin variable font is
the unmodified `@fontsource-variable/plus-jakarta-sans` 5.3.1 distribution
from [Fontsource](https://fontsource.org/fonts/plus-jakarta-sans), bundled
under [SIL OFL 1.1](OFL.txt).

In GitHub Pages settings use GitHub Actions. The Product site workflow builds
both versions on pull requests and deploys from main. Before v1.9.0, the ZIP
points at the Essentials walkthrough candidate (7654b44). The workflow checks
for the published stable release before using the pinned release ZIP.
Run the workflow manually on main if the release tag predates this site or
the deployment environment only permits main. To preview that ZIP link locally,
pass `--released` to the build command.

When changing the pinned release, update `site/build.py` and the workflow
together. Verify the ZIP, Compose tag, profiles, setup steps and screenshots.
