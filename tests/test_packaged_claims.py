"""A built package must carry the claims tables ``catpart.brep.graph`` reads.

Without them every node fails ``provenance-complete`` and STEP export from an
installed copy refuses every graph.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TABLES = "docs/evidence/data/br*claims.csv"


def test_a_built_package_carries_every_claims_table(tmp_path):
    tree = tmp_path / "tree"
    for name in ("setup.py", "pyproject.toml", "MANIFEST.in", "README.md"):
        tree.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, tree / name)
    for name in ("LICENSE", "NOTICE"):
        if (ROOT / name).is_file():
            shutil.copy(ROOT / name, tree / name)
    shutil.copytree(
        ROOT / "src",
        tree / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
    )
    (tree / "docs/evidence/data").mkdir(parents=True)
    for source in ROOT.glob(TABLES):
        shutil.copy(source, tree / "docs/evidence/data" / source.name)

    def run(*args, **env):
        return subprocess.run(
            [sys.executable, *args],
            cwd=tree,
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    run("setup.py", "-q", "build", "--build-lib", "built")
    shutil.rmtree(tree / "docs")  # only the packaged copy is left
    code = "from catpart.brep import graph as G; print(G.__file__); print(len(G.committed_claims()))"
    module, claims = run("-c", code, PYTHONPATH=str(tree / "built")).split("\n")[:2]

    from catpart.brep import graph

    assert Path(module).is_relative_to(tree / "built")
    assert int(claims) == len(graph.committed_claims()) > 0
