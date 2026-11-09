import { glob } from "astro/loaders"
import { z } from "astro/zod"
import { defineCollection } from "astro:content"

// The docs are copied in by scripts/sync-docs.mjs, which also writes the
// frontmatter: the page's title (its first heading) and the source file's
// path in the repository (which the link rewriting needs).
const docs = defineCollection({
  loader: glob({ pattern: "*.md", base: "./src/content/docs" }),
  schema: z.object({
    title: z.string(),
    source: z.string(),
  }),
})

export const collections = { docs }
