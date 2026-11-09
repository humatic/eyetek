// Rewrites the links in the repository's docs for the site.
//
// The docs are written for GitHub: they link to each other by file name
// (`user-guide.md#gestures`), to files at the repository's root
// (`CONTRIBUTING.md`, `LICENSE`), and to images in `docs/images/`. On the
// site, each doc is a page under /docs/, images live under /docs/images/,
// and everything else points at GitHub.

import { visit } from "unist-util-visit"

const GITHUB = "https://github.com/humatic/eyetek"
const BLOB = `${GITHUB}/blob/main/`

// Repository paths with a page of their own, by slug
const PAGES = { "CHANGELOG.md": "changelog", "CONTRIBUTING.md": "contributing" }

function split(url) {
  const hash = url.indexOf("#")
  return hash === -1 ? [url, ""] : [url.slice(0, hash), url.slice(hash)]
}

// Resolves `target`, relative to the repository, against the source
// file's directory ("docs" or ""), as a POSIX path.
function resolve(fromDir, target) {
  const parts = fromDir ? fromDir.split("/") : []
  for (const part of target.split("/")) {
    if (part === "..") parts.pop()
    else if (part !== "." && part !== "") parts.push(part)
  }
  return parts.join("/")
}

export function rewrite(url, source) {
  if (!url || /^(https?:|mailto:|#)/.test(url) || url.startsWith("//")) {
    // GitHub links to files that are pages here come back to the site
    if (url.startsWith(BLOB)) {
      const [file, hash] = split(url.slice(BLOB.length))
      const page = pageFor(file)
      if (page) return page + hash
    }
    return url
  }
  const [target, hash] = split(url)
  const fromDir = source.includes("/") ? source.slice(0, source.lastIndexOf("/")) : ""
  const file = resolve(fromDir, target)
  const page = pageFor(file)
  if (page) return page + hash
  if (file.startsWith("docs/images/")) {
    return `/docs/images/${file.slice("docs/images/".length)}`
  }
  if (file.startsWith("docs/")) {
    // A docs file that isn't a page (none today): show it on GitHub
    return BLOB + file + hash
  }
  return BLOB + file + hash
}

function pageFor(file) {
  if (file in PAGES) return `/docs/${PAGES[file]}/`
  const match = file.match(/^docs\/([^/]+)\.md$/)
  if (!match) return null
  return match[1] === "index" ? "/docs/" : `/docs/${match[1]}/`
}

export function remarkDocsLinks() {
  return (tree, file) => {
    const source = file.data?.astro?.frontmatter?.source ?? "docs/x.md"
    visit(tree, ["link", "image", "definition"], (node) => {
      node.url = rewrite(node.url, source)
    })
    // Raw HTML in the docs (the README-style <img> and <picture> tags)
    visit(tree, "html", (node) => {
      node.value = node.value.replace(
        /(src|srcset|href)="([^"]+)"/g,
        (_, attr, value) => `${attr}="${rewrite(value, source)}"`,
      )
    })
  }
}
