"""Reproducible, disposable workloads; timings are observations, not CI assertions."""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import PySide6
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QApplication, QTreeView

from real.search import SearchResult, SearchResultsModel
from real.sorting import FileSortModel
from real.tree import FileTreeModel
from snapshot import build_snapshot
from snapshot_compare import compare_snapshots


def elapsed(callback):
    started = time.perf_counter()
    result = callback()
    return result, (time.perf_counter() - started) * 1000


def benchmark(entries=100000, wide=10000, repeats=3, *, extended=False):
    app = QApplication.instance() or QApplication([])
    report = {
        "benchmark_version": 2,
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "qt": PySide6.__version__,
            "cpus": os.cpu_count(),
            "storage": "fresh temporary files, warm OS cache; offscreen Qt",
        },
        "input": {"entries": entries, "wide": wide, "repeats": repeats},
        "milliseconds": {},
    }
    values = report["milliseconds"]
    with tempfile.TemporaryDirectory(prefix="ftv-benchmark-") as temporary:
        root = Path(temporary).resolve()
        broad, folder = root / "broad", root / "wide"
        broad.mkdir()
        folder.mkdir()
        for number in range(wide):
            (folder / f"file_{number:06}.txt").touch()
        for number in range(entries):
            parent = broad / f"group_{number // 1000:04}"
            if number % 1000 == 0:
                parent.mkdir()
            (parent / f"item_{number:07}.txt").touch()
        gaps, previous = [], time.perf_counter()

        def heartbeat():
            nonlocal previous
            current = time.perf_counter()
            gaps.append((current - previous) * 1000)
            previous = current

        timer = QTimer()
        timer.setInterval(5)
        timer.timeout.connect(heartbeat)
        timer.start()

        def wait(condition):
            end = time.monotonic() + 120
            while not condition():
                app.processEvents()
                time.sleep(0.001)
                if time.monotonic() > end:
                    raise RuntimeError("Benchmark worker timed out")

        samples = []
        for _ in range(repeats):
            model = FileTreeModel()
            proxy = FileSortModel(model)
            tree = QTreeView()
            tree.setUniformRowHeights(True)
            tree.setModel(proxy)
            tree.resize(1000, 600)
            tree.show()

            def initial(model=model, proxy=proxy, tree=tree):
                model.set_root(folder)
                source = model.index(0, 0)
                model.fetchMore(source)
                tree.expand(proxy.mapFromSource(source))
                wait(lambda: model.root.inventory is not None)

            _, milliseconds = elapsed(initial)
            samples.append(milliseconds)
            if not values.get("directory_cached_sort"):
                _, values["directory_cached_sort"] = elapsed(
                    lambda model=model: (
                        model.set_sort_options(0, True, "None", True),
                        model.fetchMore(model.index(0, 0)),
                        wait(lambda: not model.root.fetch_pending),
                    )
                )
            model.close()
            model.index_pool.waitForDone()
            tree.close()
            tree.deleteLater()
            proxy.deleteLater()
            model.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        values["directory_initial_median"] = statistics.median(samples)
        values["directory_ui_heartbeat_max_gap"] = max(gaps, default=0)
        timer.stop()
        results = SearchResultsModel()

        def populate():
            for start in range(0, entries, 1024):
                results.append_results(
                    [
                        SearchResult(
                            str(broad / f"group_{n // 1000:04}" / f"item_{n:07}.txt"),
                            f"item_{n:07}.txt",
                            False,
                        )
                        for n in range(start, min(entries, start + 1024))
                    ]
                )

        _, values["search_result_insert"] = elapsed(populate)
        paths = [
            broad / f"group_{n // 1000:04}" / f"item_{n:07}.txt"
            for n in range(0, entries, max(1, entries // 200))
        ]
        _, values["search_200_path_lookups"] = elapsed(
            lambda: [results.file_index(path) for path in paths]
        )
        _, values["search_result_clear"] = elapsed(results.clear)
        results.close()
        before, values["snapshot_scan"] = elapsed(lambda: build_snapshot(broad))
        try:
            comparison, values["snapshot_self_compare"] = elapsed(
                lambda: compare_snapshots(before, before, include_unchanged=True)
            )
            try:
                _, values["comparison_last_page"] = elapsed(
                    lambda: comparison.page(offset=max(0, comparison.count() - 256))
                )
            finally:
                comparison.close()
        finally:
            before.close()
        if extended:
            from ui.reveal import FileRevealer
            from ui.window import MainWindow

            deep = root / "deep"
            deep.mkdir()
            target = deep
            for _ in range(64):
                target /= "d"
                target.mkdir()
            leaf = target / "leaf.txt"
            leaf.touch()
            model = FileTreeModel()
            model.set_root(deep)
            revealer = FileRevealer(model)
            found = []
            revealer.found.connect(found.append)
            _, values["deep_64_path_reveal"] = elapsed(
                lambda: (revealer.start(leaf), wait(lambda: bool(found)))
            )
            revealer.stop()
            model.close()
            model.index_pool.waitForDone()
            revealer.deleteLater()
            model.deleteLater()
            with patch("application_paths.data_directory", return_value=root / "data"):
                window = MainWindow()
                window.show()
                app.processEvents()
                page = window.real_page
                page.set_root(folder)
                wait(lambda: page.model.root.inventory is not None)
                gaps.clear()
                previous = time.perf_counter()
                timer.start()
                _, values["ctrl_a_current_folder"] = elapsed(
                    lambda: (
                        page.file_commands.select_all(),
                        wait(lambda: not page.file_commands.selection_timer.isActive()),
                    )
                )
                values["ctrl_a_ui_heartbeat_max_gap"] = max(gaps, default=0)
                report["selection_ui_heartbeat_ticks"] = len(gaps)
                timer.stop()
                if len(page.selected_paths()) != wide:
                    raise RuntimeError(
                        "Benchmark selection count differs from the directory"
                    )
                _, values["ten_selected_path_queries"] = elapsed(
                    lambda: [page.selected_paths() for _ in range(10)]
                )
                _, values["dual_layout_cycle"] = elapsed(
                    lambda: (
                        window.real_workspace.set_dual(True),
                        app.processEvents(),
                        window.real_workspace.set_dual(False),
                        app.processEvents(),
                    )
                )
                _, values["refresh_first_page"] = elapsed(
                    lambda: (
                        page.refresh_root(),
                        wait(lambda: page.model.root.inventory is not None),
                    )
                )
                window.close()
                wait(lambda: not window.isVisible())
                window.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
        if sys.platform != "win32":
            import resource

            report["process_peak_rss_mib"] = resource.getrusage(
                resource.RUSAGE_SELF
            ).ru_maxrss / (1024 if sys.platform != "darwin" else 1024**2)
    report["milliseconds"] = {k: round(v, 3) for k, v in values.items()}
    return report


def projection_benchmark(entries=30000):
    from result_tree import ResultTreeStore, TreeRecord
    from ui.result_tree import ResultTreeModel

    store, build_ms = elapsed(
        lambda: ResultTreeStore().build(
            TreeRecord(f"wide/item_{n:07}.txt", "modified", {}, {}, "Metadata")
            for n in range(entries)
        )
    )
    try:
        model = ResultTreeModel(store)
        root = model.index(0, 0)
        model.fetchMore(root)
        folder = model.index(0, 0, root)
        model.fetchMore(folder)
        _, query_ms = elapsed(lambda: [model.canFetchMore(folder) for _ in range(1000)])
        return {
            "input": {"siblings": entries, "readiness_queries": 1000},
            "milliseconds": {
                "hierarchy_build": round(build_ms, 3),
                "readiness_queries": round(query_ms, 3),
            },
            "published_rows": sum(model.loaded.values()),
            "path_cache_entries": len(store.paths),
        }
    finally:
        store.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entries", type=int, default=100000)
    parser.add_argument("--wide", type=int, default=10000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--projection", action="store_true")
    args = parser.parse_args()
    if min(args.entries, args.wide, args.repeats) <= 0:
        parser.error("Workload sizes must be positive")
    result = (
        projection_benchmark(args.entries)
        if args.projection
        else benchmark(args.entries, args.wide, args.repeats, extended=args.extended)
    )
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
