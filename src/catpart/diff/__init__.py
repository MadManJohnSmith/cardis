"""Version comparison: the structured, fail-closed diff of two CATIA docs.

The first AI-copilot primitive (dyn-34): COMPARE VERSIONS.
:func:`diff_versions` returns a schema-validated :class:`VersionDiff` and
:func:`summarize` renders it as one deterministic paragraph.
:func:`diff_sections` adds the read-side sections of the D1 prototype
(document name, container table, mesh area and approximate distance).
The console script is ``catpart-diff``.
"""

from catpart.diff.byte_attribution import (
    AttributedRegion,
    ByteDiffAttribution,
    attribute_diff_regions,
)
from catpart.diff.sections import SECTIONS_SCHEMA, diff_sections, sections_text
from catpart.diff.version_diff import (
    SCHEMA_NAME,
    SCHEMA_VERSION,
    VersionDiff,
    diff_versions,
    summarize,
)

__all__ = [
    "AttributedRegion",
    "ByteDiffAttribution",
    "SCHEMA_NAME",
    "SCHEMA_VERSION",
    "SECTIONS_SCHEMA",
    "VersionDiff",
    "attribute_diff_regions",
    "diff_sections",
    "diff_versions",
    "sections_text",
    "summarize",
]
