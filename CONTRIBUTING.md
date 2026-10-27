# Contributing to Eyetek

Thanks for your interest in Eyetek! Bug reports, ideas and pull requests
are all welcome.

- **Bugs and ideas**: open an [issue](https://github.com/humatic/eyetek/issues).
  For bugs, include the output of `eyetek doctor` and what happened (see
  [Getting help](docs/troubleshooting.md#getting-help)).
- **Larger changes**: please open an issue first to talk it over, so your
  work fits where Eyetek is going.
- **Pull requests go to the `dev` branch**, not `main`. `main` only
  changes when a release is made.

Before you open a pull request:

1. Set up Eyetek for development, as [Development](docs/development.md)
   describes.
2. Keep the change focused, with tests where it makes sense.
3. Run the checks that CI runs: `just check`, and `just webui-check` if
   you changed the web app.
4. If you changed the API, run `just codegen` and commit what it
   generates.
5. Update the docs and the [changelog](CHANGELOG.md) (under
   *Unreleased*) when users or developers would notice the change.

[Architecture](docs/architecture.md) explains how the code fits together.
By contributing, you agree that your contributions are licensed under the
[Apache License 2.0](LICENSE).
