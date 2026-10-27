# Maintaining Eyetek

Notes for maintainers: how the GitHub repository is set up, and what is
left to do. The repository is private for now; the setup keeps Actions
minutes low and leaves everything that only makes sense (or is only free)
for a public repository until it goes public.


## Branches and releases

- `main` holds releases. It only changes through pull requests.
- `dev` is where work lands. Feature branches go into `dev` (squash merge
  is fine); `dev` goes into `main` with a merge commit (not squash, or the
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


## Workflows

| Workflow | Runs on | Jobs |
|---|---|---|
| `ci.yml` (CI) | pushes to `main` and `dev`; pull requests into any branch; by hand | lint, web UI (lint, typecheck, test, build), tests and generated-code check (Linux, Python 3.12), distributions build. Linux only: about 15 minutes per run. |
| `platforms.yml` (Platforms) | by hand only (Actions > Platforms > Run workflow) | tests on Linux with Python 3.12, 3.13 and 3.14, and on macOS and Windows with 3.12 |

Every job has a timeout, workflows only get read access to the repository,
and a newer run on the same branch cancels the older one.

Private repositories pay for Actions minutes beyond the plan's quota, with
macOS minutes counting 10x and Windows 2x. That's why the full platform
matrix doesn't run on its own yet.


## Setting up GitHub (private repository)

A one-time setup, in the repository's settings on github.com.

1. **Check the plan.** On GitHub Free, rulesets (step 4) and required
   checks don't apply to private repositories; that step then waits until
   the repository is public or the organization upgrades (Team). Under the
   organization's billing settings, set an Actions budget that stops usage
   at the amount you're willing to pay (e.g. $0), so the quota can't
   overrun.

2. **Push, and let CI run once.** Required checks can only be chosen
   after they've run.

       git push origin main dev --follow-tags

   Then check Actions > CI. The jobs to require are `lint`, `webui`,
   `test` and `build`.

3. **General settings** (Settings > General):
   - Default branch: `main`.
   - Features: turn off Wiki and Projects unless used.
   - Pull Requests: allow merge commits and squash merging; turn off rebase
     merging. Turn on "Automatically delete head branches".

4. **Rulesets** (Settings > Rules > Rulesets):
   - New branch ruleset **main**: enforcement Active; target the default
     branch. Rules: Restrict deletions; Block force pushes; Require a pull
     request before merging (0 required approvals, since you can't approve
     your own; allowed methods Merge and Squash); Require status checks to
     pass, adding `lint`, `webui`, `test` and `build`. Leave the bypass
     list empty.
   - New branch ruleset **dev**: target `dev`. Rules: Restrict deletions;
     Block force pushes. Direct pushes stay allowed.
   - New tag ruleset **releases**: target the pattern `v*`. Rules:
     Restrict updates; Restrict deletions. Release tags set versions, so
     they must never move.

5. **Actions settings** (Settings > Actions > General):
   - Workflow permissions: "Read repository contents and packages
     permissions"; don't allow Actions to create or approve pull requests.
   - Artifact and log retention: 7 days (storage counts against a private
     repository's quota too).

6. **Security** (Settings > Advanced Security): turn on Dependabot alerts
   and Dependabot security updates (free for private repositories; the
   occasional security update pull request runs CI).

7. **Check it works.** A direct push to `main` should be refused:

       git push origin dev:main

   and a pull request from `dev` into `main` should wait for the four
   checks.


## When the repository goes public

Not done yet, on purpose: these cost minutes or money on a private
repository, need a public one, or would only fail until then.

| To do | Why it waits | How |
|---|---|---|
| Review the history before publishing | Anything in it becomes public | Look for secrets, private data and large files (`git log --all --stat`); models were stripped at import. The current files too: e.g. `assets/cameras.json` names machines and people ("Robert's desktop") |
| Run Platforms automatically | macOS and Windows minutes are costly on a private repo; free on a public one | In `platforms.yml`, add `pull_request: branches: [main]` and a weekly `schedule`; then require the macOS and Windows checks on `main` |
| More Python versions in CI | Minutes | Add a `python` matrix (3.12, 3.14) to `ci.yml`'s `test` job |
| Coverage report and badge | Codecov is free for public repositories | Run the CI tests with `--cov --cov-report=xml`, upload with `codecov/codecov-action`, connect the repository at codecov.io |
| README badges | They don't show for visitors of a private repository; PyPI's need a release | CI status (`ci.yml` on `main`), coverage, PyPI version, Python versions, license |
| Rulesets (if on GitHub Free) | Free plans only enforce them on public repositories | Step 4 above |
| Secret scanning and push protection | Free on public repositories (paid on private) | Settings > Advanced Security |
| Private vulnerability reporting, `SECURITY.md` | Only for public repositories | Settings > Advanced Security; `SECURITY.md` says how to report |
| Dependabot version updates | Each update pull request runs CI | A `.github/dependabot.yml` for `github-actions`, `npm` (`/webui`) and `uv`: monthly, grouped |
| Code scanning (CodeQL) | Free on public repositories | Settings > Advanced Security > Code scanning: default setup |
| Docs website and landing page | Waits for the domain; GitHub Pages from a private repository needs a paid plan | `docs/` is ready for a static site generator (e.g. MkDocs Material): plain Markdown, relative links inside `docs/`, absolute GitHub URLs to files outside it, images in `docs/images/`, Mermaid diagrams. Add a `docs.yml` workflow that builds it on pull requests and deploys it from `main`, and a landing page from the README's introduction and features; then link the package READMEs to it |
| Community files | Only useful with outside contributors | `CONTRIBUTING.md` exists. Still to add: issue and pull request templates, and a code of conduct (it needs a contact for reports) |
| Repository profile | Only seen once public | Description, website, topics, social preview image |


## Other open items

| To do | Notes |
|---|---|
| Fix the platform tests | Linux and Windows jobs failed on GitHub; their logs are needed |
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
| A contact for security reports (`SECURITY.md`) | Repository root |

`docs/status.md` is the one place for platform and feature status; the
README's platform table summarizes it. Update both when a status changes.
