// Turns ```mermaid code blocks into <pre class="mermaid"> elements, which
// the docs layout renders in the browser (mermaid is loaded only on pages
// that have one). Without this, the syntax highlighter would show the
// diagram's source as code.

import { visit } from "unist-util-visit"

function escape(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
}

export function remarkMermaid() {
  return (tree) => {
    visit(tree, "code", (node, index, parent) => {
      if (node.lang !== "mermaid" || !parent || index === undefined) return
      parent.children[index] = {
        type: "html",
        value: `<pre class="mermaid">${escape(node.value)}</pre>`,
      }
    })
  }
}
