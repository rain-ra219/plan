"""Build both Plan images from the exact Git snapshot included in the release."""

import hashlib
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "backend",
    "frontend",
    "deploy",
    "erp_mcp",
    "public_retail",
    "compose.yaml",
    "compose.public-retail.yaml",
    "compose.business.yaml",
    "compose.shared.yaml",
    ".dockerignore",
)


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    package = ROOT / "output" / ("phase1-" + revision[:7])
    package.mkdir(exist_ok=True, parents=True)
    source = package / "source.tar.gz"
    subprocess.run(
        ["git", "archive", "--format=tar.gz", "-o", source, revision, *SOURCES],
        cwd=ROOT,
        check=True,
    )
    images = {
        name: f"plan-phase1-{name}:{revision}" for name in ("backend", "frontend")
    }
    with tempfile.TemporaryDirectory(prefix="plan-build-") as tmp:
        with tarfile.open(source) as bundle:
            bundle.extractall(tmp, filter="data")
        (package / "activate.sh").write_bytes(
            (Path(tmp) / "deploy" / "activate-phase1.sh").read_bytes()
        )
        for name, image in images.items():
            subprocess.run(
                [
                    "docker",
                    "build",
                    "--platform",
                    "linux/amd64",
                    "-f",
                    name + "/Dockerfile",
                    "-t",
                    image,
                    "--build-arg",
                    "PLAN_REVISION=" + revision,
                    "--label",
                    "org.opencontainers.image.revision=" + revision,
                    ".",
                ],
                cwd=tmp,
                check=True,
            )
    (package / "VERSION").write_text(revision + "\n", "ascii", newline="\n")
    services = {**images, "queue-worker": images["backend"]}
    (package / "release-images.yaml").write_text(
        "services:\n"
        + "".join(f"  {name}:\n    image: {tag}\n" for name, tag in services.items()),
        "ascii",
        newline="\n",
    )
    subprocess.run(
        ["docker", "save", "-o", package / "images.tar", *images.values()], check=True
    )
    files = [
        "images.tar",
        "source.tar.gz",
        "release-images.yaml",
        "activate.sh",
        "VERSION",
    ]
    (package / "SHA256SUMS").write_text(
        "".join(digest(package / name) + "  " + name + "\n" for name in files),
        "ascii",
        newline="\n",
    )
    output = package.with_suffix(".tar")
    with tarfile.open(output, "w") as bundle:
        for name in [*files, "SHA256SUMS"]:
            bundle.add(package / name, arcname=name)
    if output.stat().st_size >= 512 * 1024**2:
        raise ValueError("Release exceeds inbox size limit")
    print(output, output.stat().st_size, digest(output))


if __name__ == "__main__":
    main()
