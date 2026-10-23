"""Check every SHA-256 hash in uv.lock against the digests PyPI publishes.

Usage:  uv run python scripts/verify_lock.py [path/to/uv.lock]

For each locked package (direct and transitive) this script downloads
https://pypi.org/pypi/<name>/<version>/json and compares the sha256 of every
sdist and wheel listed in uv.lock with PyPI's value for the same file name.
It exits with status 1 if any hash differs or any file or release is missing.

Standard library only, so it can run before the project's dependencies are
installed.
"""

import json
import sys
import tomllib
import urllib.request
from pathlib import Path


def pypi_digests(name, version):
    """Return {filename: sha256} for one release, as published by PyPI."""
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=30) as response:
        release = json.load(response)
    return {file["filename"]: file["digests"]["sha256"] for file in release["urls"]}


def locked_files(package):
    """Yield (filename, sha256) for the sdist and every wheel of a lock entry."""
    entries = list(package.get("wheels", []))
    if "sdist" in package:
        entries.append(package["sdist"])
    for entry in entries:
        filename = entry["url"].rsplit("/", 1)[-1]
        algorithm, _, digest = entry["hash"].partition(":")
        if algorithm != "sha256":
            raise ValueError(f"unexpected hash algorithm in {filename}: {algorithm}")
        yield filename, digest


def main():
    lock_path = Path(sys.argv[1] if len(sys.argv) > 1 else "uv.lock")
    lock = tomllib.loads(lock_path.read_text())

    failures = 0
    files_checked = 0
    packages_checked = 0
    for package in lock["package"]:
        # The project itself is a local "virtual" entry with nothing to download.
        if "registry" not in package.get("source", {}):
            continue
        name, version = package["name"], package["version"]
        try:
            published = pypi_digests(name, version)
        except Exception as error:  # a missing release must fail the check
            print(f"FAIL {name} {version}: cannot fetch release from PyPI ({error})")
            failures += 1
            continue

        packages_checked += 1
        for filename, digest in locked_files(package):
            files_checked += 1
            if filename not in published:
                print(f"FAIL {name} {version}: {filename} is not published on PyPI")
                failures += 1
            elif published[filename] != digest:
                print(f"FAIL {name} {version}: {filename} hash mismatch")
                print(f"     uv.lock: {digest}\n     PyPI:    {published[filename]}")
                failures += 1
        print(f"ok   {name} {version}")

    print(f"\n{packages_checked} packages, {files_checked} files checked, {failures} failures")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
