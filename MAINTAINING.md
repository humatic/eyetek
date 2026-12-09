# Maintaining Eyetek

Notes for maintainers: how the GitHub repository is set up, and what is
left to do.


## Branches and releases

- `main` holds releases. It only changes through pull requests.
- `dev` is where work lands, also only through pull requests. Feature
  branches go into `dev` (squash merge is fine); `dev` goes into `main` with a merge commit (not squash, or the
  two branches' histories drift apart and every later merge conflicts).
- A release is a `vX.Y.Z` tag on `main`, which also sets the packages'
  version (see [Versions](docs/repository.md#versions)). To release:
  move the changelog's *Unreleased* entries under the new version, update
  [`docs/status.md`](docs/status.md) if anything changed status, merge a
  `dev` → `main` pull request, then tag the merge commit on `main` and push
  the tag:

      git switch main && git pull
      git tag -a v0.7.0 -m "eyetek 0.7.0: <summary>"
      git push origin v0.7.0

  Then deploy the site from the tag, so that eyetek.io's docs are the
  release's ([`site/infra/README.md`](site/infra/README.md)):

      gh workflow run site.yml --ref v0.7.0 -f site=eyetek.io


## Workflows

| Workflow | Runs on | Jobs |
|---|---|---|
| `ci.yml` (CI) | pushes to `main` and `dev`; pull requests into any branch; by hand | lint, web UI (lint, typecheck, test, build), site (build), tests and generated-code check (Linux, Python 3.12), distributions build. Linux only: about 15 minutes per run. |
| `platforms.yml` (Platforms) | pull requests into `main`; weekly on `main`; by hand | tests on Linux with Python 3.12, 3.13 and 3.14, and on macOS and Windows with 3.12 |
| `installers.yml` (Installers) | `v*` tags; pushes to `pyapp`; by hand | the desktop installers for Linux, Windows and macOS, each tried once |
| `site.yml` (Site) | by hand only | builds `site/` and deploys it to `dev.eyetek.io` or `eyetek.io` ([`site/infra/README.md`](site/infra/README.md)) |
| CodeQL | GitHub's default setup (Settings > Advanced Security), not a file here | code scanning of Python, JavaScript/TypeScript and the workflows |

Dependabot ([`.github/dependabot.yml`](.github/dependabot.yml)) opens
grouped version-update pull requests into `dev` monthly, and security
updates as they come.

Every job has a timeout, workflows only get read access to the repository,
and a newer run on the same branch cancels the older one (except a site
deploy, which finishes first).

Actions minutes are free on a public repository, on every platform.


## How GitHub is set up

Settings that live on github.com rather than in the repository. Change
them there, and update this list.

- **Rulesets** (Settings > Rules > Rulesets):
  - **main and dev**, on both branches, for everyone (no bypass list):
    no deletion, no force push, changes only through a pull request
    (merge commits or squash), and CI's `lint`, `webui`, `site`, `test`
    and `build` checks must pass (from GitHub Actions only).
  - **main and dev: approval**, on both branches: a pull request needs
    one approval, from someone other than whoever pushed last; a new push
    dismisses it. Repository admins may bypass this, in pull requests
    only. GitHub never lets you approve your own pull request, so as an
    admin you merge your own by ticking "Merge without waiting for
    requirements to be met (bypass rules)"; CI must still pass, as the
    other ruleset has no bypass. It's a ruleset of its own so that the
    bypass covers only the approval.
  - **release tags**, on `v*`: tags can't be moved or deleted. Release
    tags set versions, so they must never move.
- **General**: default branch `main`; Wiki and Projects off; merge
  commits and squash merging allowed, rebase merging off; head branches
  deleted after merging.
- **Actions**: workflows get read-only repository access by default and
  can't approve pull requests; runs from outside contributors' pull
  requests wait for approval.
- **Environments**: `dev.eyetek.io` and `eyetek.io`, for the Site
  workflow ([`site/infra/README.md`](site/infra/README.md)). `eyetek.io`
  only deploys from `main` and `v*` tags.
- **Advanced Security**: Dependabot alerts and security updates, secret
  scanning with push protection, private vulnerability reporting
  ([`SECURITY.md`](SECURITY.md)), and CodeQL code scanning (default
  setup).

A direct push to `main` or `dev` is refused (`git push origin dev:main`
says so); work goes through a branch and a pull request:

    git switch -c my-change dev
    git push -u origin my-change
    gh pr create --base dev


## Still to do on GitHub

| To do | How |
|---|---|
| Require the Platforms checks on `main` | Once Platforms has run on a pull request into `main`, add its checks to a ruleset on `main` only (the `main and dev` ruleset covers `dev` too, where Platforms doesn't run on pull requests) |
| More Python versions in CI | Add a `python` matrix (3.12, 3.14) to `ci.yml`'s `test` job, if Platforms on pull requests into `main` isn't soon enough |
| Coverage report and badge | Run the CI tests with `--cov --cov-report=xml`, upload with `codecov/codecov-action`, connect the repository at codecov.io |
| More README badges | Coverage, PyPI version and Python versions, after the first PyPI release |
| Code of conduct | Needs a contact for reports. Then link it from `CONTRIBUTING.md` |
| Repository profile | Website (`https://eyetek.io`, once it's deployed) and a social preview image (Settings > General; 1280×640) |
| `eyetek.io`'s CloudFront pricing plan | `dev.eyetek.io` is on a flat-rate plan with its firewall; choose one for `eyetek.io` too, in the CloudFront console |


## Other open items

| To do | Notes |
|---|---|
| Release workflow and PyPI | `release.yml` on `v*` tags: build, check, publish with PyPI trusted publishing (no token) behind a `pypi` environment that needs approval, TestPyPI first; create the GitHub release. After the first release: in `README.md`, replace the Install section as its comment says; in `docs/installation.md`, put "Install from PyPI" first and remove its "Not available yet" note; in `docs/raspberry-pi.md`, replace the wheel-copying step with `pip install eyetek`; in `docs/status.md`, update the PyPI row and the roadmap |
| Replace placeholder screenshots | `docs/images/calibration.png`, `tracking-test.png`, `gesture-recording.png`, `gesture-test.png`, `monitor.png` and `demo.png` are placeholders, as they need a camera. Overwrite them with screenshots of the same proportions, then remove the "Screenshot coming soon" from their alt text and the comments above them in `docs/user-guide.md`. The others were taken with headless Chrome at twice the density of a 1280-pixel-wide window, scaled to 1600 pixels wide, from a data folder with sample calibrations and gestures |


## Docs waiting on the author

The docs leave room for these, without visible placeholders: an HTML
comment marks where each belongs.

| To add | Where |
|---|---|
| A short video or GIF of Eyetek in use, as the README's main image; the demo video also as MP4 or on a video site (the `.webm` link doesn't play everywhere) | `README.md` (comment above the image), `docs/faq.md`, `packages/eyetek/README.md` |
| Performance and accuracy: frame rates, latency, CPU and memory use, accuracy after calibration, time to calibrate and train | A new `docs/performance.md`; comments in `docs/faq.md`, `docs/installation.md` (requirements), `docs/raspberry-pi.md`, `docs/index.md` |
| A comparison with alternatives (dedicated eye trackers, built-in OS eye control, head-mouse tools, browser gaze libraries) | A new `docs/comparison.md`; comments in `README.md` and `docs/index.md` |
| A model card: how the gaze model was trained, on what data, its limits, and the weights' license | A new `docs/models.md`; comment in `docs/index.md` |
| A guide for assistive use (AAC, caregivers), ideally reviewed by an OT or SLP | A new `docs/assistive-use.md`; comment in `docs/index.md` |
| Citation (`CITATION.cff`) and its authors | Comment in `README.md` |
| Tested steps to start Eyetek at login on macOS and Windows | `docs/user-guide.md#start-eyetek-at-login` |
| Whether uv's prebuilt Python works on a Pi 5 (simpler than pyenv) | Comment in `docs/raspberry-pi.md` |

`docs/status.md` is the one place for platform and feature status; the
README's platform table summarizes it. Update both when a status changes.
