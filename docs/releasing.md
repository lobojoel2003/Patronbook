# Releasing Patronbook

Versions follow [Semantic Versioning](https://semver.org/): `MAJOR.MINOR.PATCH`.
Every published build also has a **build number**, the run number of the release
workflow, which is stamped into the container (`PATRONBOOK_BUILD`), shown in the page
footer and in `/healthz`, tagged on the image as `build-<number>` and recorded in the
release's `build-info.json`.

## Steps

1. Update `__version__` in `patronbook/__init__.py`.
2. Move the `Unreleased` notes in `CHANGELOG.md` under a new `## [X.Y.Z] - YYYY-MM-DD`
   heading and update the comparison links at the bottom.
3. Commit, push to `main`, and wait for CI to pass.
4. Tag and push:

   ```bash
   git tag -a vX.Y.Z -m "Patronbook X.Y.Z"
   git push origin vX.Y.Z
   ```

The **Release** workflow then:

1. checks that the tag matches `__version__` and that the changelog has a section for it;
2. runs the full CI suite against the tagged commit;
3. builds the sdist and wheel, `build-info.json` and `SHA256SUMS`;
4. builds and pushes a `linux/amd64` + `linux/arm64` image to GHCR, tagged `X.Y.Z`,
   `X.Y`, `X`, `latest`, `build-<number>` and `sha-<commit>`;
5. creates the GitHub Release with the changelog section as notes and the files attached.

A version with a suffix such as `1.1.0-rc.1` is published as a pre-release and does not
move `latest`. To rebuild an existing tag, run the workflow by hand and enter the tag.
