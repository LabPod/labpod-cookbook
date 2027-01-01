import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote


PRIVATE_REFERENCE = re.compile(
    r"\blabpod#\d+\b|\b[a-z0-9-]+\.(?:internal|lan)\b(?![(\[=]|\.\w)",
    re.IGNORECASE,
)
GITHUB_REPOSITORY = re.compile(
    r"\b(?:github\.com[:/]|raw\.githubusercontent\.com/)([a-z0-9-]+)/([a-z0-9_.-]+)",
    re.IGNORECASE,
)
LABPOD_NAME = re.compile(r"(?<![\w.-])labpod-[a-z0-9_.-]+", re.IGNORECASE)
PUBLIC_REPOSITORIES = {"labpod-connect", "labpod-cookbook", "labpod-images"}
LOCAL_REFERENCES = {
    "labpod-rstudio",
    "/usr/local/bin/labpod-rstudio",
    "${XDG_RUNTIME_DIR:-/tmp}/labpod-rstudio-",
    "labpod-rstudio.sh",
    "context/labpod-rstudio.sh",
    "r-statistics/template/context/labpod-rstudio.sh",
}


def has_private_reference(text):
    text = unquote(text).replace("\\/", "/")
    if PRIVATE_REFERENCE.search(text):
        return True
    for match in GITHUB_REPOSITORY.finditer(text):
        owner = match[1].lower()
        repo = match[2].lower().rstrip(".").removesuffix(".git")
        if repo not in PUBLIC_REPOSITORIES and (
            owner == "labpod" or repo == "labpod" or repo.startswith("labpod-")
        ):
            return True
    for match in LABPOD_NAME.finditer(text):
        token = match.group().lower().rstrip(".")
        if token.removesuffix(".git") in PUBLIC_REPOSITORIES:
            continue
        after = text[match.end():]
        # The image contract's character class follows the public package prefix.
        if after.startswith("[") and token.removesuffix("-") in PUBLIC_REPOSITORIES:
            continue
        prefix = re.search(r"""(?:^|[\s"'`=(<])([^\s"'`=(<]*)$""", text[:match.start()])
        before = prefix[1] if prefix else ""
        if prefix and before + token in LOCAL_REFERENCES and not after.startswith(("/", "#")):
            continue
        if re.fullmatch(r"labpod-cookbook(?:-[a-z0-9-]+)", token):
            if before.lower() == "ghcr.io/labpod/" and after.startswith(":"):
                continue
            if before.lower() == "https://github.com/labpod/labpod-cookbook/pkgs/container/":
                continue
        return True
    return False


def text_violations(text, location):
    for number, line in enumerate(text.splitlines(), start=1):
        if has_private_reference(line):
            yield f"{location}:{number}"


def notebook_violations(value, location):
    if isinstance(value, str):
        yield from text_violations(value, location)
    elif isinstance(value, dict):
        for key, item in value.items():
            field = f"{location}.{key}" if location else key
            if has_private_reference(key):
                yield f"{location}: notebook field name"
            elif (key in {"source", "text"} or "/" in key) and isinstance(item, list) and all(
                isinstance(part, str) for part in item
            ):
                yield from text_violations("".join(item), field)
            else:
                yield from notebook_violations(item, field)
    elif isinstance(value, list):
        for number, item in enumerate(value):
            yield from notebook_violations(item, f"{location}[{number}]")


def data_violations(raw, location):
    if location.endswith(".ipynb"):
        try:
            notebook = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            yield f"{location}: invalid notebook JSON"
        else:
            for field in notebook_violations(notebook, ""):
                yield f"{location}:{field}"
    elif b"\0" not in raw:
        yield from text_violations(raw.decode(errors="replace"), location)


def file_violations(path):
    if has_private_reference(str(path)):
        yield "tracked filename contains a private reference"
    elif path.is_symlink():
        yield from text_violations(os.readlink(path), str(path))
    elif path.parent == Path("dist") and path.suffix == ".tar":
        try:
            with tarfile.open(path) as archive:
                for member in archive:
                    if has_private_reference(member.name):
                        yield f"{path}: archive member name"
                    elif member.isfile():
                        with archive.extractfile(member) as stream:
                            yield from data_violations(stream.read(), f"{path}:{member.name}")
                    elif member.issym() or member.islnk():
                        yield from text_violations(member.linkname, f"{path}:{member.name}")
        except (tarfile.TarError, EOFError):
            yield f"{path}: unreadable tar"
    elif path.is_file():
        yield from data_violations(path.read_bytes(), str(path))


if __name__ == "__main__":
    paths = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0")
    violations = [
        violation
        for name in filter(None, paths)
        for violation in file_violations(Path(os.fsdecode(name)))
    ]
    for location in violations:
        print(f"Public reference check failed at {location!r}", file=sys.stderr)
    if violations:
        print(
            "Remedy: reword or remove the reference. A legitimate public name goes in "
            "PUBLIC_REPOSITORIES or LOCAL_REFERENCES in scripts/check-public-references.py.",
            file=sys.stderr,
        )
    sys.exit(bool(violations))
