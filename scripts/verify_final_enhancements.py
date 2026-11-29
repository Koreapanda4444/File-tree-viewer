"""Final explorer integration checks; all fixtures and settings are disposable."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import verify_enhancements as support

from real.search import SearchResult, SearchResultsModel
from snapshot import build_snapshot
from snapshot_compare import SnapshotChangeKind, compare_snapshots

APP, wait_for = support.APP, support.wait_for


class IntegrationChecks(unittest.TestCase):
    close_window = support.WindowChecks.close_window

    def setUp(self):
        support.WindowChecks.setUp(self)
        self.addCleanup(APP.clipboard().clear)

    def test_comparison_metadata_and_deleted_items_are_not_content_proofs(self):
        root = self.base / "snapshot"
        root.mkdir()
        (root / "deleted.txt").write_text("before", encoding="utf-8")
        before = build_snapshot(root)
        self.addCleanup(before.close)
        (root / "deleted.txt").unlink()
        after = build_snapshot(root)
        self.addCleanup(after.close)
        comparison = compare_snapshots(before, after, include_unchanged=True)
        self.addCleanup(comparison.close)
        deleted = comparison.page(kinds=[SnapshotChangeKind.DELETED])
        self.assertEqual(len(deleted), 1)
        self.assertIsNone(deleted[0].after)
        self.assertNotIn("digest", deleted[0].before)

    def test_search_categories_do_not_resolve_to_actionable_paths(self):
        model = SearchResultsModel()
        self.addCleanup(model.close)
        path = self.base / "한글 space.txt"
        model.append_results([SearchResult(str(path), path.name, False)])
        self.assertIsNone(model.path_from_index(model.index(1, 0)))
        self.assertEqual(model.path_from_index(model.file_index(path)), path)


if __name__ == "__main__":
    unittest.main()
