// @ts-check
import { unified } from "@astrojs/markdown-remark"
import sitemap from "@astrojs/sitemap"
import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "astro/config"

import { remarkDocsLinks } from "./src/lib/remark-docs-links.mjs"
import { remarkMermaid } from "./src/lib/remark-mermaid.mjs"

// The site is static: every route becomes an index.html in dist/, which
// S3 and CloudFront serve (see infra/ for the URL rewrite CloudFront needs).
export default defineConfig({
  site: process.env.SITE_URL ?? "https://dev.eyetek.io",
  output: "static",
  trailingSlash: "ignore",
  integrations: [sitemap()],
  vite: {
    plugins: [tailwindcss()],
    // mermaid is one large chunk, loaded only by docs pages that have a
    // diagram, so its size is fine
    build: { chunkSizeWarningLimit: 2048 },
  },
  markdown: {
    // The remark pipeline, for the docs' link rewriting (see src/lib/)
    processor: unified({ remarkPlugins: [remarkDocsLinks, remarkMermaid] }),
    shikiConfig: {
      themes: { light: "github-light", dark: "github-dark" },
      defaultColor: false,
    },
  },
})
