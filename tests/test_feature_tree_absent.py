"""A part with no feature tree gets no ``feature_tree`` block, as in the port."""

from catpart.geometry import display, export


def test_the_display_summary_omits_an_empty_feature_tree():
    scan = display.scan_part(bytes(64), [], [])
    tree = display.scan_feature_tree(bytes(64))
    assert not tree.has_tree
    summary, _, _ = export._display_summary(None, scan, tree, export.grid.scan_part(bytes(64)))
    assert "feature_tree" not in summary
