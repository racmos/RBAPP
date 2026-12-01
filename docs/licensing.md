# Licensing

What Rift Manager is allowed to use, under which licence, and what still needs a human decision (F12-R30,
unit F12-h). Every line ends with **OK** or an **action** for the owner. This document is an inventory, not
legal advice: the owner reviews it and signs it off before go-live.

## The project's own licence

Status: **not yet decided: owner decision.** The repository has no `LICENSE` file, so no licence is granted to anyone
for the project's own code; nothing in this document invents one. Action: the owner chooses a licence (or
keeps the code unlicensed) and adds the `LICENSE` file; then update this section.

Whatever the choice, the Riot Games assets below are never covered by the project's licence: they belong to
Riot Games and are used under its fan-content policy.

## Riot Games assets

| Asset | Where | Terms | Status |
|---|---|---|---|
| Card names, card texts, card images | the catalog (`rbcards`), the card images folder `CARD_IMAGES_DIR` (never in git), the Riot gallery sync | Riot Games' "Legal Jibber Jabber" fan-content policy: free, no paywall, the disclaimer below | OK while the app stays free and shows the disclaimer |
| The Summoner's Rift map background | `frontend/assets-src/new_rift.webp` (source, not shipped), `frontend/src/assets/bg/new_rift-1920.webp`, `new_rift-1280.webp`, `new_rift-portrait.webp` (shipped) | Same policy (Riot Games artwork from the design handoff) | OK while the app stays free and shows the disclaimer |
| Game terms (Riftbound, domain and card type names) | the whole app | Same policy | OK |

Disclaimer, shown on the in-app pages `/riftbound/app/legal/terms` and `/riftbound/app/legal/about`:

> Rift Manager was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.

Any monetisation (ads, paid features, donations tied to access) is outside the policy: the app has none
(`docs/knowledge/product.md`: no payments). Action: the owner re-reads the current policy text on Riot's site
before go-live (it can change; this repository never fetches it).

## Brand assets

| Asset | Where | Owner | Status |
|---|---|---|---|
| Rift Manager logo (mark and wordmark) | sources `frontend/assets-src/brand/*.webp` (not shipped); traced SVGs `frontend/src/assets/brand/*.svg`; icons and favicons in `frontend/public/` generated from them | Supplied by the project owner (2026-10-19) | OK (owner's own asset) |

## Price data

| Source | How | Status |
|---|---|---|
| Cardmarket price guide and product files | Downloaded by the server (`daily_prices` job, allow-listed hosts only); no user data is sent to Cardmarket. Rift Manager is not affiliated with Cardmarket; prices are shown as information only. | Action: the owner checks Cardmarket's terms for the public price-guide files before go-live |
| Riot card gallery | Fetched by the server (`riot_sync` job) for card data and images; no user data is sent | Covered by the Riot policy above |

## Fonts

Both fonts are bundled into the build (`dist/assets/*.woff2`, latin and latin-ext subsets only, imported by
`frontend/src/styles/fonts.css`); no font is loaded from a third-party host (`npm run check:dist` refuses one).

| Font | Package | Licence | Licence file shipped with the build | Status |
|---|---|---|---|---|
| Manrope (variable) | `@fontsource-variable/manrope` | OFL-1.1 (SIL Open Font License 1.1) | `frontend/public/licenses/OFL-Manrope.txt` → `/riftbound/app/licenses/OFL-Manrope.txt` | OK |
| Space Grotesk (variable) | `@fontsource-variable/space-grotesk` | OFL-1.1 (SIL Open Font License 1.1) | `frontend/public/licenses/OFL-SpaceGrotesk.txt` → `/riftbound/app/licenses/OFL-SpaceGrotesk.txt` | OK |

The licence files are the packages' `LICENSE` files copied unchanged; `npm run check:dist` fails when one is
missing from the build or is not the OFL 1.1 text, and the About page links both. When a font package is
updated, copy its `LICENSE` again.

## Third-party software

The tables below are generated from the installed metadata by `scripts/licenses.py` (standard library only,
no network). Refresh them after any dependency change, from the repository root, with the project's
virtual environment and after `npm ci` in `frontend/`:

```bash
venv/bin/python scripts/licenses.py --write   # rewrite the generated blocks
venv/bin/python scripts/licenses.py --check   # exit 1 when this document is stale
```

`tests/test_licensing.py` fails when a direct dependency of `requirements.txt` or `frontend/package.json` is
missing from these tables or listed with another version. "OK" means the licence is on the script's
permissive list; "Owner review" means it is not (copyleft, unknown or missing) and it is listed again under
"Needs owner review". The script never judges a licence.

### Python (`requirements.txt`, direct dependencies)

Licence = `License-Expression` of the installed metadata, else a one-line `License` field, else the
`License ::` classifiers. The test tools (`pytest`, `pytest-cov`, `pytest-flask`, `PyYAML`) are not used
by the running app.

<!-- BEGIN python (generated by scripts/licenses.py) -->
| Package | Version | Licence | Status |
|---|---|---|---|
| pytest | 8.3.4 | MIT | OK |
| pytest-cov | 6.0.0 | MIT | OK |
| pytest-flask | 1.3.0 | MIT | OK |
| PyYAML | 6.0.3 | MIT | OK |
| pydantic | 2.10.5 | MIT | OK |
| Flask | 3.1.0 | BSD License | OK |
| click | 8.1.8 | BSD License | OK |
| Werkzeug | 3.1.3 | BSD License | OK |
| Jinja2 | 3.1.5 | BSD License | OK |
| itsdangerous | 2.2.0 | BSD License | OK |
| blinker | 1.9.0 | MIT License | OK |
| MarkupSafe | 3.0.2 | BSD License | OK |
| Flask-Login | 0.6.3 | MIT | OK |
| psycopg | 3.2.13 | LGPL-3.0-only | Owner review |
| SQLAlchemy | 2.0.36 | MIT | OK |
| Flask-SQLAlchemy | 3.1.1 | BSD License | OK |
| Flask-Migrate | 4.1.0 | MIT | OK |
| alembic | 1.20.0 | MIT | OK |
| Mako | 1.4.3 | MIT | OK |
| Flask-WTF | 1.3.0 | BSD License | OK |
| WTForms | 3.2.2 | BSD License | OK |
| Flask-Limiter | 4.1.1 | MIT | OK |
| limits | 5.8.0 | MIT | OK |
| ordered-set | 4.1.0 | MIT License | OK |
| Deprecated | 3.0.0 | MIT | OK |
| wrapt | 2.5.1 | BSD-2-Clause | OK |
| altcha | 2.3.0 | MIT License | OK |
| Pillow | 13.0.0 | MIT-CMU | OK |
| pyotp | 2.10.0 | MIT | OK |
| segno | 1.6.6 | BSD License | OK |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | OK |
| cffi | 2.1.1 | MIT-0 | OK |
| pycparser | 3.12 | BSD-3-Clause | OK |
| requests | 2.32.3 | Apache-2.0 | OK |
| python-dotenv | 1.0.1 | BSD-3-Clause | OK |
| gunicorn | 23.0.0 | MIT | OK |
<!-- END python -->

### npm, shipped in the build (`frontend/package.json` `dependencies`)

<!-- BEGIN npm-dependencies (generated by scripts/licenses.py) -->
| Package | Version | Licence | Status |
|---|---|---|---|
| @fontsource-variable/manrope | 5.3.0 | OFL-1.1 | OK |
| @fontsource-variable/space-grotesk | 5.3.0 | OFL-1.1 | OK |
| @tanstack/react-query | 5.104.1 | MIT | OK |
| altcha | 2.3.0 | MIT | OK |
| i18next | 26.4.2 | MIT | OK |
| react | 19.3.0 | MIT | OK |
| react-dom | 19.3.0 | MIT | OK |
| react-i18next | 17.0.15 | MIT | OK |
| react-router | 8.4.0 | MIT | OK |
| workbox-window | 7.4.1 | MIT | OK |
<!-- END npm-dependencies -->

### npm, build and test tools, not shipped (`frontend/package.json` `devDependencies`)

<!-- BEGIN npm-dev-dependencies (generated by scripts/licenses.py) -->
| Package | Version | Licence | Status |
|---|---|---|---|
| @eslint/js | 9.39.5 | MIT | OK |
| @testing-library/dom | 10.4.2 | MIT | OK |
| @testing-library/jest-dom | 7.0.1 | MIT | OK |
| @testing-library/react | 16.3.3 | MIT | OK |
| @testing-library/user-event | 14.6.7 | MIT | OK |
| @types/jsdom | 30.0.0 | MIT | OK |
| @types/node | 24.19.1 | MIT | OK |
| @types/react | 19.3.0 | MIT | OK |
| @types/react-dom | 19.3.0 | MIT | OK |
| @vite-pwa/assets-generator | 1.0.4 | MIT | OK |
| @vitejs/plugin-react | 6.1.1 | MIT | OK |
| eslint | 9.39.5 | MIT | OK |
| eslint-plugin-jsx-a11y | 6.10.2 | MIT | OK |
| eslint-plugin-react-hooks | 7.1.1 | MIT | OK |
| globals | 17.13.0 | MIT | OK |
| jsdom | 30.1.2 | MIT | OK |
| msw | 3.0.2 | MIT | OK |
| postcss | 8.5.29 | MIT | OK |
| potrace | 2.1.8 | GPL-2.0 | Owner review |
| prettier | 3.9.9 | MIT | OK |
| sharp | 0.35.5 | Apache-2.0 | OK |
| svgo | 4.1.0 | MIT | OK |
| typescript | 6.0.3 | Apache-2.0 | OK |
| typescript-eslint | 8.71.1 | MIT | OK |
| vite | 8.3.2 | MIT | OK |
| vite-plugin-pwa | 1.3.0 | MIT | OK |
| vitest | 5.0.3 | MIT | OK |
| vitest-axe | 0.1.0 | MIT | OK |
<!-- END npm-dev-dependencies -->

## Needs owner review

Licences that are not on the permissive list. They are listed, not judged: the owner decides (with advice when
needed) whether each one is acceptable for the way it is used, then records the decision here.

<!-- BEGIN needs-review (generated by scripts/licenses.py) -->
- psycopg 3.2.13 (Python): LGPL-3.0-only
- potrace 2.1.8 (npm dev tool, not shipped): GPL-2.0
<!-- END needs-review -->

Context for the owner (facts, not a judgement): `psycopg` is the PostgreSQL driver the server imports at run
time and is not modified; `potrace` is used only by `npm run brand:trace`, a by-hand script that traced the
logo, and is never part of the build.
