# Contributing to ipwho-django

Notes for maintainers. To use the package, see the [README](README.md).

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e .
python -m unittest                # a real Django app against a stand-in API
bash scripts/check_package.sh     # builds, installs the wheel and type-checks it with mypy (needs network for pip)
```

CI (`.github/workflows/ci.yml`) runs both on every pull request, the tests on Python 3.10 with Django 5.2 and on Python 3.15 with Django 6.1. It has no API key and makes no calls to api.ipwho.org.

`tests/reply-91.0.0.1.json` is a reply captured from the live API.

## Publishing to PyPI

Set the version in `src/ipwho_django/_version.py` (the tests check the `User-Agent` for it). Then, from a fresh clone of `main`: `python -m unittest`, `python -m build`, `twine check --strict dist/*`, `twine upload dist/*`. Before the first release, delete the "Until the first release" line from the README.

## Layout

`src/ipwho_django/_core.py` (address cleaning, the API call, the cache and the country rules; no Django in it, and the same file is used in our other Python integrations) · `middleware.py` · `decorators.py` · `tests/` · `example/app.py` · `scripts/`.
