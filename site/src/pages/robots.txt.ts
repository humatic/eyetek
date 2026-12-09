import type { APIRoute } from "astro"

// Only eyetek.io is indexed: any other build (dev.eyetek.io, a preview)
// asks crawlers to stay away, so search results lead to the real site.
// The sitemap follows SITE_URL (astro.config.mjs).
export const GET: APIRoute = ({ site }) => {
  const production = site?.hostname === "eyetek.io"
  const sitemap = new URL("sitemap-index.xml", site).href
  const body = production
    ? `User-agent: *\nAllow: /\nSitemap: ${sitemap}\n`
    : `User-agent: *\nDisallow: /\n`
  return new Response(body, { headers: { "Content-Type": "text/plain" } })
}
