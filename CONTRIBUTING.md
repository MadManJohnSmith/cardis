# Contributing

```console
$ python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'
$ npm ci    # the pinned JS linter; scripts/check.sh and the pre-commit hook need it
$ git config core.hooksPath scripts/hooks    # fast guards on each commit
$ scripts/check.sh    # pinned ruff + pytest + the port/ cargo suite (mirrors CI)
```

CI runs `pytest` on both Python 3.11 and Python 3.14 (`requires-python = ">=3.11"`).
To verify Python 3.11 compatibility locally:

```console
$ python3.11 -m venv .venv311 && .venv311/bin/pip install -e '.[test]'
$ .venv311/bin/python -m pytest -q
```

Or with [`uv`](https://docs.astral.sh/uv/):

```console
$ uv venv --python 3.11 .venv311 && uv pip install --python .venv311/bin/python -e '.[test]'
$ .venv311/bin/python -m pytest -q
```

The corpus is never committed, downloaded or cached: CI runs fixture-free
(ADR-0003), and real fitness runs happen locally on the machine holding
`corpus/`, then publish to `gh-pages`.

Work is tracked in [GitHub Issues](https://github.com/MadManJohnSmith/cardis/issues)
with the triage labels in [docs/agents/triage-labels.md](docs/agents/triage-labels.md).
Pull requests to `main` go through the required CI checks. Another check warns
when a pull request breaks the [protected paths](docs/agents/protected-paths.txt)
rules for frozen ADRs, manifests and append-only evidence. Agents working on the repository follow
[AGENTS.md](AGENTS.md). Domain terms are defined in [GLOSSARY.md](GLOSSARY.md).

## Licensing and CLA

CARDIS (first published as catpart-parser) is dual-licensed under the GNU AGPL-3.0-only and a commercial
license ([COMMERCIAL.md](COMMERCIAL.md)). To keep both possible, every
contribution is made under the [Contributor License Agreement](CLA.md):
opening a pull request means you accept it for that contribution, and the
maintainer may ask for an explicit confirmation before merging. Only submit
work you wrote yourself or may license, and never material taken from
Dassault Systèmes binaries, SDKs or leaked specifications.

## Picking an issue

Start from the map issue
[#798](https://github.com/MadManJohnSmith/cardis/issues/798): it lists
each published figure, its gap and the issues that own it, with a work order.
Take an issue labelled `ready-for-agent` that has no open blocker and no
assignee.

## Further reading

- [How it's built](docs/architecture.md) and [Our method](docs/architecture.md#our-method)
- [Full results](docs/results.md)
- [Roadmap](docs/ROADMAP.md)

