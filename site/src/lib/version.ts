// The version the docs were built from, for display: "v0.10.0" on a release
// tag, else git's description of the checkout ("v0.10.0-39-gf84493c")
export interface VersionInfo {
  describe: string
  release: string | null
  exact: boolean
  commit: string | null
  date: string
}

export function versionLabel(v: VersionInfo): string {
  return v.exact && v.release ? `v${v.release}` : v.describe
}
