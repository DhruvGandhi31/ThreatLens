"""Build the Lambda deployment package: build/lambda.zip (Python 3.12, Linux arm64).

Run from anywhere: `uv run python infra/build_lambda.py`.

- Third-party wheels are the runtime dependencies pinned in uv.lock, installed with hash checking.
  boto3 is not packaged: the Lambda Python runtime provides it.
- The zip is reproducible on any build machine (sorted entries, fixed timestamps, LF line endings
  for our own text files, no host-specific RECORD lines), so Terraform only redeploys when the
  code, fixtures or dependencies actually change.
- Nothing is deleted. Dependencies are installed once per lock state into build/deps-<hash>/;
  old ones can be cleared by hand.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
PACKAGE = BUILD / "lambda.zip"
SOURCES = ("ingestion", "pipeline")
FIXTURES = Path("datasets") / "fixtures"
PLATFORM = "aarch64-manylinux2014"
PYTHON = "3.12"
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
INSTALLER_FILES = {"bin", ".lock"}  # uv's console-script launchers and lock: host-specific, unused
TEXT_SUFFIXES = {".py", ".md"}  # git on Windows may check these out with CRLF line endings


def uv() -> list[str]:
    found = os.environ.get("UV") or shutil.which("uv")
    return [found] if found else [sys.executable, "-m", "uv"]


def run(*args: str) -> str:
    result = subprocess.run([*uv(), *args], cwd=ROOT, check=True, capture_output=True, text=True)  # noqa: S603
    return result.stdout


def install_dependencies() -> Path:
    requirements = run(
        "export", "--frozen", "--no-default-groups", "--no-emit-project", "--no-header",
        "--format", "requirements-txt",
    )  # fmt: skip
    digest = hashlib.sha256(f"{PLATFORM}|{PYTHON}|{requirements}".encode()).hexdigest()[:16]
    target = BUILD / f"deps-{digest}"
    if target.is_dir():
        return target
    BUILD.mkdir(exist_ok=True)
    staging = BUILD / f"deps-{digest}.partial-{uuid.uuid4().hex[:8]}"
    staging.mkdir()
    requirements_file = staging / "requirements.txt"
    requirements_file.write_text(requirements, encoding="utf-8")
    run(
        "pip", "install", "--target", str(staging / "python"), "--no-deps", "--require-hashes",
        "--only-binary", ":all:", "--python-platform", PLATFORM, "--python-version", PYTHON,
        "--requirement", str(requirements_file),
    )  # fmt: skip
    staging.rename(target)
    return target


def package_files(dependencies: Path) -> Iterator[tuple[str, Path]]:
    """(archive name, file) pairs: dependencies, then the two packages, then the fixtures."""
    roots = [(dependencies / "python", dependencies / "python")]
    roots += [(ROOT, ROOT / name) for name in SOURCES]
    roots += [(ROOT, ROOT / FIXTURES)]
    for base, top in roots:
        for path in sorted(top.rglob("*")):
            name = path.relative_to(base)
            if name.parts[0] in INSTALLER_FILES or "__pycache__" in name.parts:
                continue
            if path.is_file() and path.suffix != ".pyc":
                yield name.as_posix(), path


def stored_bytes(name: str, data: bytes) -> bytes:
    """The bytes stored for an archive entry, the same whichever OS runs the build."""
    own = name.split("/", 1)[0] in SOURCES or name.startswith(f"{FIXTURES.as_posix()}/")
    if own and Path(name).suffix in TEXT_SUFFIXES:
        return data.replace(b"\r\n", b"\n")  # fixture JSON is byte-pinned and never rewritten
    if name.endswith(".dist-info/RECORD"):
        # Drop entries for the launchers left out above: their names differ by OS (idna.exe).
        lines = data.decode("utf-8").splitlines(keepends=True)
        kept = [line for line in lines if line.split("/", 1)[0] not in INSTALLER_FILES]
        return "".join(kept).encode("utf-8")
    return data


def write_zip(dependencies: Path) -> None:
    entries = sorted(package_files(dependencies))
    with zipfile.ZipFile(PACKAGE, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in entries:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, stored_bytes(name, path.read_bytes()))


def main() -> None:
    write_zip(install_dependencies())
    data = PACKAGE.read_bytes()
    print(f"{PACKAGE.relative_to(ROOT).as_posix()}  {len(data)} bytes")
    print(f"sha256  {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
