"""CARDIS: reader for CATIA V5 ``.CATPart``/``.CATProduct`` binaries.

The distribution is ``cardis`` (first published as ``catpart-parser``);
the import name stays ``catpart``.

The package is Python-first, src-layout, with a stdlib-only core
(ADR-0002: docs/adr/0002-python-first-parser.md). Parser docstrings cite
the Phase 1 evidence note (docs/evidence/2026-11-07-container-triage.md)
and the byte ranges that justify each structure they parse.
"""
