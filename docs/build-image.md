# Building container images

For VM-alpha, use the [release procedure](fork-and-deployment.md#subsequent-releases)
to build and verify the native ARM64 image. For a new installation, run
the commands below in Bash from the repository root. The build host needs
Git, Python 3, tar and Docker with BuildKit.

## Prepare a clean build

Build from a committed revision. The archive excludes untracked environment
files and keys. The version script writes the full commit and its 12-character
tag into the temporary copy. The dashboard uses the commit to refresh cached
scripts and styles when the image changes.

```bash
set -euo pipefail
REV=$(git rev-parse HEAD)
SHA=${REV:0:12}
BUILD_DIR=$(mktemp -d)
git archive "$REV" | tar -x -C "$BUILD_DIR"
"$BUILD_DIR/scripts/generate-build-info.sh" "$REV" "$SHA"
```

The Node.js 24 stage runs `npm ci --omit=dev` and builds the Sentry browser
bundle. The runtime stage uses the pinned Python interpreter and installs
the locked production dependencies with `uv sync --locked --no-dev`.

## Local image

Use the prepared directory in the same shell. The fresh installation guide
uses the tag `simplelogin/app:local`.

```bash
docker build --label "org.opencontainers.image.revision=$REV" \
  -t simplelogin/app:local "$BUILD_DIR"
docker run --rm simplelogin/app:local python -c \
  'from app.build_info import SHA1, VERSION; print(SHA1, VERSION)'
```

Check that the output matches `$REV` and `$SHA`. Remove the temporary
directory after the build.

## Publishing a multi-architecture image

Use a registry and repository you control. Create a Buildx builder once with
`docker buildx create --use`. Set `IMAGE` to the repository name without a tag.
The following command publishes both architectures.

```bash
docker buildx build --platform linux/amd64,linux/arm64 --push \
  --label "org.opencontainers.image.revision=$REV" \
  -t "${IMAGE:?Set IMAGE to the destination repository}:$SHA" "$BUILD_DIR"
```
