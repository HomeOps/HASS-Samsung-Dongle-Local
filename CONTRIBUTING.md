# Contributing

## One change per pull request

A pull request does one thing. A feature, a bug fix, a refactor, a comment or documentation
clean-up and a formatting pass are each their own pull request, even when they touch the same
file.

- If the description needs "and" or "also" to cover what the diff does, split it.
- Leave code, comments and docstrings unrelated to your change as they are. Many comments here
  record protocol behaviour that was expensive to find; removing one is a change in its own right
  and needs its own justification.
- A refactor that a feature depends on goes first, in its own pull request.

Pull requests that mix changes will be sent back to be split before they are reviewed.

## Before opening a pull request

- Branch from `main`; nothing is committed to `main` directly.
- Title the pull request as a [Conventional Commit](https://www.conventionalcommits.org/)
  (`feat:`, `fix:`, `docs:`, ...). The title becomes the changelog entry and decides the version
  bump.
- Do not edit `version` in `manifest.json`, `.release-please-manifest.json` or `CHANGELOG.md`.
  The release pull request does that.
- All checks must pass: Hassfest, HACS, pytest and the docker smoke test.
- Tests must not need real certificate material. Stub `build_contexts` and the `DongleClient`
  methods as the existing tests do.
- Behaviour claimed for an appliance you have not tested needs a captured response from a real
  one in the test fixtures, not an assumed one.
