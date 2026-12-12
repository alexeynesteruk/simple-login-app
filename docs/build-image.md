# Building container images

For VM-alpha, follow the [release procedure](fork-and-deployment.md#subsequent-releases)
to build a single ARM64 image from a clean commit and verify its version.
The multi-architecture example below is for publishing to a registry.

## Publishing a multi-architecture image

Create a Buildx builder once.

```bash
docker buildx create --use
```

Replace `simplelogin/name:tag` with the destination repository and tag.

```bash
docker buildx build --platform linux/amd64,linux/arm64 --push -t simplelogin/name:tag .
```
