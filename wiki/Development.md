# Development

```
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt && pip install -e .
pytest            # tests build their own sample files
ruff check . && ruff format --check .
```

For CBR, CB7 and CBT support during development you need `libarchive` and
`unar` (which provides `lsar` and `unar`) installed on your machine. The
Docker image includes both.

To build the image locally for experiments: `docker build -t glossbox:dev .`
Normal builds happen on GitHub (see [Builds and releases](Builds-and-Releases)).

See [docs/architecture.md](https://github.com/AshenKeep/glossbox/blob/main/docs/architecture.md) for how the pieces fit together.
