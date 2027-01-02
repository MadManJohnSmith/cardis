"""Ship the committed claims tables inside the built package.

``catpart.brep.graph`` refuses any node whose claim id has no row in
``docs/evidence/data/br*claims.csv``. Those files stay where they are (they
are evidence); the build copies them next to the module, so there is no second
committed copy to drift. Everything else is configured in ``pyproject.toml``.
"""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithClaims(build_py):
    def run(self) -> None:
        super().run()
        if getattr(self, "editable_mode", False):
            return  # an editable install reads the checkout
        target = Path(self.build_lib, "catpart", "brep", "claims")
        self.mkpath(str(target))
        for source in sorted(Path("docs/evidence/data").glob("br*claims.csv")):
            self.copy_file(str(source), str(target / source.name))


setup(cmdclass={"build_py": BuildWithClaims})
