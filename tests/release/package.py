#!/usr/bin/env python3
"""Export a pinned tree, excluding inherited submission assets and local builds."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import io
from pathlib import Path
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[2]
ACCEPTANCE = "tests/evidence/proj7-acceptance-1226"
PERFORMANCE = "tests/evidence/proj7-perf-current-1226"
PATHS = (".dockerignore", ".gitattributes", ".gitignore", "Makefile", "Dockerfile",
         "LICENSE", "LICENSES", "README.md", "README.buaa.md", "README.en.md", "src", "tests",
         "docs", "submit/proj7-final")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def acceptance(sha, tree):
    # Historic exports predate the versioned acceptance bundle.
    if not git("ls-tree", sha, ACCEPTANCE):
        return None
    pin = git("show", f"{sha}:{ACCEPTANCE}/version")
    tested, source = pin.decode().splitlines()
    if git("rev-parse", tested, tested + ":src") != pin:
        raise ValueError("invalid historical evidence version")
    raw = git("show", f"{sha}:{ACCEPTANCE}/dual.tar.xz")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:xz") as bundle:
        for path in ("./matrix/version", "./paired/version", "./demo.version"):
            if bundle.extractfile(path).read() != pin:
                raise ValueError(f"{path} does not match the tested revision")
    if git("ls-tree", sha, PERFORMANCE):
        measured = git("show", f"{sha}:{PERFORMANCE}/dual.tar.xz")
        with tarfile.open(fileobj=io.BytesIO(measured), mode="r:xz") as bundle:
            env = bundle.extractfile("./environment").read().splitlines()
            if env[1:3] != pin.splitlines() or bundle.extractfile("./replica/version").read() != pin:
                raise ValueError("performance and acceptance revisions differ")
        sums = (f"{sha256(raw).hexdigest()}  {ACCEPTANCE}/dual.tar.xz\n"
                f"{sha256(measured).hexdigest()}  {PERFORMANCE}/dual.tar.xz\n")
        trace = f"{ACCEPTANCE}/stream-traces.tar.xz"
        if git("ls-tree", sha, trace):
            data = git("show", f"{sha}:{trace}")
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as bundle:
                if bundle.extractfile("./version").read() != pin:
                    raise ValueError("stream test and acceptance revisions differ")
            sums += f"{sha256(data).hexdigest()}  {trace}\n"
        if git("show", f"{sha}:tests/release/archives.sha256") != sums.encode():
            raise ValueError("evidence checksums do not match")
    # Preserve the RC2 archives as historical controls. RC3 has its own
    # regression logs, performance samples and independently pinned tree.
    fresh = "tests/evidence/proj7-rc3"
    if git("ls-tree", sha, fresh):
        pin = git("show", f"{sha}:{fresh}/version")
        tested, source = pin.decode().splitlines()
        if git("rev-parse", tested, tested + ":src") != pin:
            raise ValueError("incorrect RC3 test revision")
        for line in git("show", f"{sha}:{fresh}/manifest.sha256").decode().splitlines():
            expected, name = line.split("  ", 1)
            if sha256(git("show", sha + ":" + name)).hexdigest() != expected:
                raise ValueError("RC3 evidence mismatch: " + name)
    if source != tree:
        raise ValueError("acceptance and export have different source trees")
    return tested


def package(revision, output):
    sha = git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    tree = git("rev-parse", sha + ":src").decode().strip()
    diff = git("diff", "--binary", "--full-index", "41290d3", sha, "--", "src")
    if diff != git("show", sha + ":submit/proj7-final/source.diff"):
        raise ValueError("source.diff does not match the exported revision")
    tested = acceptance(sha, tree)
    timestamp = int(git("show", "-s", "--format=%ct", sha))
    date = datetime.fromtimestamp(timestamp, timezone.utc).timetuple()[:6]
    manifest = []
    archive = io.BytesIO(git("archive", "--format=tar", sha, "--", *PATHS))
    with tarfile.open(fileobj=archive) as source, zipfile.ZipFile(output, "x") as z:
        def put(name, data, executable=False):
            info = zipfile.ZipInfo("proj7/" + name, date)
            info.create_system = 3
            info.external_attr = (0o100755 if executable else 0o100644) << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
            manifest.append(f"{sha256(data).hexdigest()}  {name}\n")

        for item in source:
            if item.isdir():
                continue
            if not item.isfile():
                raise ValueError(item.name)
            put(item.name, source.extractfile(item).read(), item.mode & 0o111)
        version = f"revision {sha}\nsource-tree {tree}\n"
        if tested:
            version += f"acceptance {tested}\n"
        put("VERSION", version.encode())
        put("SHA256SUMS", "".join(manifest).encode())

    with zipfile.ZipFile(output) as z:
        for line in z.read("proj7/SHA256SUMS").decode().splitlines():
            digest, name = line.split("  ", 1)
            if digest != sha256(z.read("proj7/" + name)).hexdigest():
                raise ValueError(name)
        if len(z.namelist()) != len(manifest):
            raise ValueError("incomplete archive")
    print(sha, tree, len(manifest), "files")
    print(sha256(output.read_bytes()).hexdigest(), output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package(args.revision, args.output)
