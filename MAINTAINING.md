# Maintaining Eyetek

## Branches

- `main` holds releases. It changes only through pull requests, and CI
  must pass before a merge.
- `dev` is where work lands, by direct push or pull request. Contributors'
  pull requests go into `dev`.
- Merge `dev` into `main` with a merge commit, not a squash, so the two
  branches don't drift apart.

## Releasing

1. In `CHANGELOG.md`, move the *Unreleased* entries under the new version
   (`## 1.2.0 (date)`), which becomes the release's notes.
2. Open a `dev` → `main` pull request and run [Release
   QA](docs/release-qa.md) on it: Quick QA for development builds,
   In-depth QA for production releases. Tick the list off in the pull
   request, then merge it.
3. Tag the merge commit on `main` and push the tag. The tag sets the
   packages' version ([Versions](docs/repository.md#versions)), so
   release tags can't be moved or deleted.

       git switch main && git pull
       git tag -a v1.2.0 -m "eyetek 1.2.0"
       git push origin v1.2.0

   Pushing the tag runs **Installers**, which builds and tries the three
   installers, then publishes them as the tag's GitHub release, and
   **PyPI**, which publishes the Python packages. If a run fails, re-run
   it; if the tagged code is at fault, release a patch version.

4. Deploy the site from the tag:

       gh workflow run site.yml --ref v1.2.0 -f site=eyetek.io

## Workflows

| Workflow | Runs |
|---|---|
| CI (`ci.yml`) | On pushes to `main` and `dev`, and on pull requests. Lint, tests, web UI, site build, package build. |
| Platforms (`platforms.yml`) | By hand, for release QA. Tests on macOS, Windows and each supported Python. |
| Installers (`installers.yml`) | By hand, for release QA, and on `v*` tags. Builds and tries the desktop installers; on a tag, publishes them as its GitHub release. |
| PyPI (`pypi.yml`) | On `v*` tags: builds the Python packages and publishes them to PyPI, each from its own environment (`pypi-eyetek`, `pypi-eyetek-client`, `pypi-eyetek-mouse`, `pypi-eyetek-demo`). On pull requests into `main`, and by hand, it only builds and checks them. |
| Site (`site.yml`) | By hand. Deploys the site to `dev.eyetek.io` or `eyetek.io` ([`site/infra/README.md`](site/infra/README.md)). |

## Repository settings

Branch and tag rules are rulesets (Settings > Rules). The site's deploy
targets, and PyPI's trusted publishers, are environments (Settings >
Environments). Security reports come in through private vulnerability
reporting ([`SECURITY.md`](SECURITY.md)).
