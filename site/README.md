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
both languages and runs `python site/test_downloads.py` on pull requests.
It deploys on main and on stable releases. Run it manually on main if the
release tag predates the site changes or the environment only permits main.

The workflow reads the latest stable GitHub release at build time. Until its
tag includes the launchers, Compose file and Essentials configuration, the
site uses the immutable walkthrough preview (7654b44). Compatible releases
link to the uploaded, nonempty `i-love-open-converter-<version>-quick-start.zip`
asset when available. Otherwise the download is the source archive for that
tag. The separate source link and guides follow the same revision.

To preview the published version from a shell with GitHub CLI access, run
the following commands at the repository root.

```sh
gh release view --json tagName,isDraft,isPrerelease,assets > ../release.json
tag=$(jq -r '.tagName' ../release.json)
gh api 'repos/{owner}/{repo}/contents' -X GET -f ref="refs/tags/$tag" --jq '.[] | select(.type=="file") | .name' > ../files.txt
python site/build.py ../iloc-pages-release --release ../release.json ../files.txt
```

For each release, verify the extracted ZIP, Compose tag, profiles, setup
steps and screenshots. If you add the ZIP after publication, run the
workflow again to refresh the download.
