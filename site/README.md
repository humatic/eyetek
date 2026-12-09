# Eyetek's site

The landing page and documentation site at [eyetek.io](https://eyetek.io),
with a staging copy at `dev.eyetek.io`: a static site built with
[Astro](https://astro.build), TypeScript and Tailwind CSS, and hosted on
S3 and CloudFront.

## The documentation

The site carries its own copy of the repository's docs, taken from the
checkout it's built from. `npm run sync` (which `dev` and `build` run
first) copies `docs/*.md`, `CHANGELOG.md` and `CONTRIBUTING.md` into
`src/content/docs/`, `docs/images/` into `public/docs/images/`, and the
checkout's version (`git describe`) into `src/generated/version.json`,
which the footer and every docs page show. All of that is generated and
ignored by git.

Each doc becomes a page under `/docs/` (`docs/faq.md` is `/docs/faq/`,
`CHANGELOG.md` is `/docs/changelog/`), rendered at build time. Links
between docs, written for GitHub, are rewritten to those pages, images to
`/docs/images/`, and links to other repository files to GitHub
(`src/lib/remark-docs-links.mjs`). The one mermaid diagram is drawn in the
browser (`src/lib/remark-mermaid.mjs`). The sidebar's order is
`src/lib/docs-nav.ts`; a new doc that isn't listed there still builds,
under "More".

The site is rebuilt and deployed with each minor release, so it documents
the current release. Older versions are in the repository's history.

## Working on it

Node 22 or newer.

```bash
npm ci
npm run dev       # http://localhost:4321, rebuilding as files change
npm run build     # type-checks, then builds into dist/
npm run preview   # serves dist/
```

The landing page is `src/pages/index.astro`. Its introduction video is
hosted apart from the site (the page names where), with its poster in
`public/video/`. For an image or video that isn't made yet, the
`Placeholder` component holds its place and says what goes there.
Layouts are in `src/layouts/`, and the theme (colors, type, the docs'
prose styles) in `src/styles/global.css`. The design is deliberately
plain: near-black on near-white, hairline rules, Inter, and the logo's
blue as the one accent. Dark mode follows the system, with a toggle in
the header that remembers a choice.

## Illustrations

The page's two illustrations are in `src/assets/illustrations/`, each in
a light and a dark version of the same size and composition:
`hero-*.webp` (4:3) and `pipeline-*.webp` (16:7). `ThemedImage` shows the
one for the current theme, and Astro resizes both at build time into AVIF
and WebP at several widths. Only the visible version is downloaded.

To replace one, keep its proportions and its name, and save it as WebP at
quality 95, about 2048 pixels wide: larger adds nothing, as the page shows
them at most about 550 pixels wide (1100 on high-density screens). They're
flat illustrations in the site's palette, with no text:

| Use | Light | Dark |
|---|---|---|
| Background | `#f3f3f3` | `#141414` |
| Ink | `#0f0f0f` | `#e8e8e8` |
| Mid gray | `#868686` | `#989898` |
| Light gray | `#d7d7d7` | `#262626` |
| Accent, for the one element that matters | `#2e64a6` | `#79a7e2` |

Make the light version first, then the dark one as an edit of it, which
keeps the composition identical.

## Deploying

With the **Site** workflow: Actions > Site > Run workflow, choosing the
branch or tag to build and the site (`dev.eyetek.io`, or `eyetek.io`
from `main` or a release tag):

```bash
gh workflow run site.yml --ref dev -f site=dev.eyetek.io
```

[`infra/README.md`](infra/README.md) describes both sites' AWS setup,
how the workflow signs in, and deploying by hand.
