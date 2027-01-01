import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory


def write_fixtures(root, private):
    repo = "labpod-" + "example-private"
    issue = "LabPod" + "#42"
    host = "node.inter" + "nal"
    repo_link = "https://github.com/example/" + "labpod/issues/42"

    (root / "example.txt").write_text(
        f"See https://github.com/LabPod/{repo}." if private else
        "See https://github.com/LabPod/labpod-images.git. "
        "See https://github.com/LabPod/labpod-connect and "
        "https://github.com/example/project/issues/42. "
        "See issue 3 and PR #5. Use #42, color #333 and threading.local(). "
        "Connect to notebook.local or store results in /home/jovyan/Work."
    )
    template = root / "example/template"
    template.mkdir(parents=True, exist_ok=True)
    (template / "README.md").write_text(issue if private else "Example bundle")
    # These JSON escapes and list chunks require scanning the decoded notebook.
    notebook = {
        "nbformat": 4, "nbformat_minor": 5, "metadata": {},
        "cells": [{
            "id": "example", "cell_type": "code", "metadata": {}, "execution_count": 1,
            "source": ["# " + host[:4], host[4:]] if private else ["# Public example"],
            "outputs": [{
                "output_type": "stream", "name": "stdout",
                "text": repo_link if private else (
                    "Listening on http://127.0.0.1:8888 and http://notebook.local:8888"
                ),
            }],
        }],
    }
    raw = json.dumps(notebook).replace("labpod/issues", r"\u006cabpod/issues")
    (root / "example.ipynb").write_text(raw)

    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    with tarfile.open(dist / "example.tar", "w") as archive:
        content = (
            f"https://github.com/LabPod/{repo}.git" if private else
            "ghcr.io/labpod/labpod-cookbook-example:v1-cpu\n"
            "https://github.com/LabPod/labpod-cookbook/pkgs/container/labpod-cookbook-example"
        ).encode()
        member = tarfile.TarInfo("README.md")
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
        # Bundle build contexts can ship notebooks alongside other text.
        source = host if private else "# Public example"
        content = json.dumps({"cells": [{"source": [source]}]})
        content = content.replace(host, host.replace(".", r"\u002e")).encode()
        member = tarfile.TarInfo("context/example.ipynb")
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))


if __name__ == "__main__":
    checker = Path(__file__).with_name("check-public-references.py").resolve()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        write_fixtures(root, private=False)
        subprocess.run(["git", "add", "."], cwd=root, check=True)
        command = [sys.executable, str(checker)]
        subprocess.run(command, cwd=root, check=True)

        write_fixtures(root, private=True)
        result = subprocess.run(command, cwd=root, capture_output=True, text=True)
        assert result.returncode == 1, result
        for location in (
            "example.txt:1",
            "example.ipynb:cells[0].source:1",
            "example.ipynb:cells[0].outputs[0].text:1",
            "example/template/README.md:1",
            "dist/example.tar:README.md:1",
            "dist/example.tar:context/example.ipynb:cells[0].source:1",
        ):
            assert location in result.stderr, result.stderr
        assert "example-private" not in result.stderr, result.stderr
        assert "Remedy:" in result.stderr and "PUBLIC_REPOSITORIES" in result.stderr, result.stderr
        print("Public reference fixtures passed.")
