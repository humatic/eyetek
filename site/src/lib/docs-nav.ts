// The docs sidebar: the pages in reading order, grouped as docs/index.md
// groups them. Slugs are the files' names in docs/ (plus "changelog" and
// "contributing" from the repository's root). A page that isn't listed
// here still builds, and shows up under "More".

export interface DocsGroup {
  label: string
  slugs: string[]
}

export const DOCS_NAV: DocsGroup[] = [
  { label: "Get started", slugs: ["index", "installation", "user-guide", "raspberry-pi"] },
  { label: "Evaluating Eyetek", slugs: ["faq", "status", "changelog"] },
  { label: "Using Eyetek", slugs: ["troubleshooting", "cli", "glossary"] },
  { label: "Building on Eyetek", slugs: ["integration"] },
  { label: "Working on Eyetek", slugs: ["architecture", "development", "repository", "contributing"] },
]

// Shorter names for the sidebar, where a page's heading is long
export const SHORT_TITLES: Record<string, string> = {
  index: "Overview",
  faq: "FAQ",
  cli: "Command line",
  repository: "Repository and builds",
}

export function docsPath(slug: string): string {
  return slug === "index" ? "/docs/" : `/docs/${slug}/`
}
