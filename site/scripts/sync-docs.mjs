// Copies the repository's documentation into the site, for the build.
//
// The site ships its own copy of the docs, taken from the checkout it's
// built from: docs/*.md, CHANGELOG.md and CONTRIBUTING.md go to
// src/content/docs/ (with a title and their source path as frontmatter),
// docs/images/ to public/docs/images/, and the checkout's version to
// src/generated/version.json. All of it is generated and ignored by git.
//
//     node scripts/sync-docs.mjs

import { execSync } from "node:child_process"
import fs from "node:fs"
import path from "node:path"

const site = path.resolve(import.meta.dirname, "..")
const repo = path.resolve(site, "..")
const content = path.join(site, "src", "content", "docs")
const images = path.join(site, "public", "docs", "images")
const generated = path.join(site, "src", "generated")

// Files outside docs/ that join the docs, by the slug they get
const extra = {
  changelog: "CHANGELOG.md",
  contributing: "CONTRIBUTING.md",
}

function reset(dir) {
  fs.rmSync(dir, { recursive: true, force: true })
  fs.mkdirSync(dir, { recursive: true })
}

function title(markdown, fallback) {
  const match = markdown.match(/^# (.+)$/m)
  return match ? match[1].trim() : fallback
}

function frontmatter(fields) {
  const lines = Object.entries(fields).map(
    ([key, value]) => `${key}: ${JSON.stringify(value)}`,
  )
  return `---\n${lines.join("\n")}\n---\n\n`
}

function copyDoc(source, slug) {
  const markdown = fs.readFileSync(path.join(repo, source), "utf8")
  const out = frontmatter({ title: title(markdown, slug), source }) + markdown
  fs.writeFileSync(path.join(content, `${slug}.md`), out)
}

function version() {
  const git = (args) =>
    execSync(`git ${args}`, { cwd: repo, encoding: "utf8" }).trim()
  let describe = "unknown"
  try {
    describe = git("describe --tags --always --dirty")
  } catch {
    // Not a git checkout (e.g. a source archive)
  }
  // "v0.10.0-39-gf84493c" -> "0.10.0", or the tag itself when on it
  const release = describe.match(/^v?(\d+\.\d+\.\d+)/)?.[1] ?? null
  return {
    describe,
    release,
    // True on a release tag itself; false with commits on top, or local changes
    exact: /^v?\d+\.\d+\.\d+$/.test(describe),
    commit: safe(() => git("rev-parse --short HEAD")),
    date: new Date().toISOString().slice(0, 10),
  }
}

function safe(fn) {
  try {
    return fn()
  } catch {
    return null
  }
}

reset(content)
reset(images)
fs.mkdirSync(generated, { recursive: true })

const docs = path.join(repo, "docs")
for (const name of fs.readdirSync(docs).sort()) {
  if (!name.endsWith(".md")) continue
  copyDoc(path.join("docs", name), name.slice(0, -3))
}
for (const [slug, source] of Object.entries(extra)) {
  copyDoc(source, slug)
}
for (const name of fs.readdirSync(path.join(docs, "images"))) {
  fs.copyFileSync(path.join(docs, "images", name), path.join(images, name))
}

const info = version()
fs.writeFileSync(
  path.join(generated, "version.json"),
  JSON.stringify(info, null, 2) + "\n",
)
console.log(
  `Synced docs for Eyetek ${info.describe} into ${path.relative(site, content)}`,
)
