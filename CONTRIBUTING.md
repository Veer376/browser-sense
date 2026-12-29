# Contributing

Pick a [free job](https://github.com/Veer376/browser-sense/issues?q=is%3Aopen+label%3A%22help+wanted%22+no%3Aassignee) and write there before you start, so that two people don't do the same. For something bigger of your own, open an issue first. Small, focused changes are the easiest to accept.

## Where things are

| Folder | What is in it |
|---|---|
| `skills/browser-sense/` | Everything that gets installed: the skill, its references and the `pw` command |
| `tests/` | Unit tests, and live tests that drive a real browser |
| `website/` | The website, including the page people meet during setup (`setup/`) |
| `scripts/brand.cjs` | Redraws the icons after you change the cursor in the skill |

## Run the tests

```bash
python3 -m unittest discover -s tests    # fast
python3 scripts/e2e.py                   # live, in headless browsers of their own
```

You need Python 3.9, Node.js 20 and Google Chrome, or newer. The live tests use temporary home folders and never touch your Chrome profile. Tests for contact sheets also need Pillow (`python3 -m pip install Pillow`) and are skipped without it.

## Before you open a pull request

- Add a test that fails without your change.
- Change the matching page in `references/`: agents read those, so a wrong sentence there is a bug.
- If the skill changed, raise the version in `.claude-plugin/plugin.json` and `skills/browser-sense/scripts/pw_update.py`.
- Leave out tokens, cookies and recordings of private pages. `python3 scripts/check_publication.py` looks for the usual accidents.

Your work is licensed under the [Apache License 2.0](LICENSE).
