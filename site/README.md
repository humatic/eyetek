# Eyetek's site

The landing page and documentation site at [eyetek.io](https://eyetek.io)
(for now, `dev.eyetek.io`): a static site built with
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

The landing page is `src/pages/index.astro`; its two image placeholders
and the video placeholder are `Placeholder` components with a brief for
the asset that replaces each. Layouts are in `src/layouts/`, and the
theme (colors, type, the docs' prose styles) in `src/styles/global.css`.
The design is deliberately plain: near-black on near-white, hairline
rules, Inter, and the logo's blue as the one accent. Dark mode follows the
system, with a toggle in the header that remembers a choice.

## Deploying

```bash
npm run build
SITE_BUCKET=<bucket> SITE_DISTRIBUTION_ID=<id> npm run deploy
```

[`infra/README.md`](infra/README.md) describes the bucket, distribution
and the CloudFront Function the site needs, and `SITE_URL` for building
for another name.
