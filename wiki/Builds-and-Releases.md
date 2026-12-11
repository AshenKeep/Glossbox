# Builds and releases (GitHub Actions)

`.github/workflows/build.yml` runs on GitHub. **Releases are automatic:** the
version number in `pyproject.toml` is the trigger, and there is nothing to tag
by hand.

| You do | GitHub Actions does | Image tag published |
|---|---|---|
| Push any commit, any branch | lint, tests, then build | `ghcr.io/ashenkeep/glossbox:sha-<short commit>` |
| Push to `main` with a **new** version in `pyproject.toml` | lint, tests, build, then creates the `v<version>` git tag and a GitHub Release (notes taken from `CHANGELOG.md`) | `ghcr.io/ashenkeep/glossbox:<version>` plus the `sha-` tag |
| Push to `main` with an already-released version | lint, tests, then build | only the `sha-` tag; the version image is never overwritten |
| Open a pull request | lint, tests and a test build | nothing is published |

No floating tags (`latest`, `main`) are published, so compose files always pin
an exact version.

- **Each release** bumps the version in `pyproject.toml` and
  `src/glossbox/__init__.py`, adds a `CHANGELOG.md` section, and updates the
  `image:` tag in `docker-compose.yml`. The tests fail the build if any of
  these disagree, so a mismatched release can't be published.
- **To test one specific commit,** set the compose `image:` to its `sha-` tag.
  The tag is shown in the Actions run and on the repo's Packages page.
- The workflow uses the repository's built-in `GITHUB_TOKEN`. No extra secrets
  need setting up. A tag created by that token does not start a second build.

### The wiki

These pages live in the `wiki/` folder of the repository. On every push to
`main` that changes that folder, `.github/workflows/wiki.yml` copies it to the
wiki, so the wiki always matches the code. Edit the files in the repository,
not on the wiki's website: anything changed there is overwritten by the next
push.

**First time only:** GitHub creates a wiki's own repository only when a first
page is saved by hand, and has no way for a workflow to do it. Until then the
**wiki** job fails with "Wiki not created yet". Open the repository's **Wiki**
tab, click **Create the first page**, save it with any text, then run the job
again (**Actions → wiki → Run workflow**). The first run replaces that page
with these ones.
