# File Tree Viewer

English | [한국어](README.ko.md)

## Overview

File Tree Viewer is a Python and PySide6 Windows application that combines a real
file explorer, a virtual folder-tree editor and a Snapshot-based change planner.
Manage files directly, sketch a directory structure independently, or prepare a
set of changes and inspect the result before applying it to disk.

## Features

### Real File System

Browse folders through tabs, breadcrumbs, favorites and an editable address bar.
Search file names or contents, preview text, images and binary data, edit text,
compare text files and inspect file metadata. Copy, move, rename and other file
commands work directly on the selected files, with session Undo for supported operations.

Real also provides an optional **Dual pane** mode with independent navigation,
views and current-folder filters. Copy or move selections to the opposite pane,
swap paths, or use **F6** to focus the other pane. **Ctrl+Shift+D** toggles the mode.
Folder filters cover the complete current directory, including entries not yet
paged onto the screen, and remain separate from recursive search.

Image previews support zoom buttons, wheel zoom, 100%, fit, scroll/drag panning
and a separate read-only window. Very large images use a bounded decoded preview.
**Workspace → Compare and analyze → File Hash — SHA-256** calculates a streaming hash, compares it with
an entered hash or another file, and supports cancellation and copying.

### Tree-centered navigation

Choose **Tree Focus**, **Explorer** or **Compact** from the Real layout selector
or **View → Explorer layout**. These configurations reuse the same model and
selection. Both panes retain their own tree visibility, layout and navigation;
switching out of dual-pane mode restores the previous single-pane layout.

**Tree actions** expands a selected folder to a bounded depth, collapses loaded
subtrees or reveals the selected path. Nested path lookup expands ancestors without
changing the explorer root. Folder selection updates the adjacent listing, with a
persistent path label and shared selection. **Show structure summary…** reuses
folder-size inspection/cache to show counts, depth, bytes and leading extensions.

**Files** holds common file operations. **Workspace** groups exploration, Plan/design,
comparison/analysis and history/recovery tools; existing commands and shortcuts remain.
See the [tree navigation guide](docs/usage.md#tree-focused-navigation) for scope and limits.

### Comparison, search and file-operation improvements

**Tree comparison…** in Snapshot comparison, folder comparison and Plan Diff shows
hierarchical change evidence with status/path filters and before/after details.
Deleted entries and structural ancestors are read-only; metadata equality and
move/rename candidates remain distinct from verified SHA-256 results.

Real search keeps **List results** and adds **Tree results**, using the same search
engine and exports. Matched items retain preview/file commands; synthetic ancestor
paths cannot be used for file changes. **Last Operation** now includes measured
bytes, current paths, available estimates and selected failed-file retries with
fresh source/destination validation. Clipboard, drag/drop and explicit **Open With…**
reuse the existing file engine and desktop services.

See the [usage guide](docs/usage.md#final-explorer-improvements),
[measured performance](docs/performance.md) and [Windows desktop checklist](docs/windows-validation.md).

### ZIP, Quick Look and folder totals

Double-click a ZIP in Real or choose **Workspace → Explore → Browse ZIP…** to browse its
read-only folder tree, metadata and bounded previews. Extract selected files,
folders or the whole archive into a **new output folder**, with progress and
cancellation. Existing outputs are preserved; extraction is blocked in read-only mode.

Press **Space** while a Real file view has focus for **Quick Look**. Use arrow keys
for previous/next files and Space or Esc to close. Text, images, Hex and a bounded
first-page PDF preview share the existing preview engines. Text inputs keep their
normal Space behavior. Both explorer panes are supported.

Right-click a folder and choose **Calculate folder size…**, or use the Workspace
command for the current folder. Background inspection reports logical/unique bytes,
available allocated blocks, file/folder counts and partial results. Explicitly
calculated totals also appear in Details and Size. A bounded, short-lived cache
avoids repeated scans; **Recalculate** requests current data.

See the [usage guide](docs/usage.md#zip-archive-explorer) for limits and freshness rules.

### Read-only browsing

The header's **Read-only mode** button blocks actual file changes through Real,
Plan Apply, synchronization, Undo, recovery and Virtual export. Browsing, search,
comparison, analysis, hash calculation, staging and saving new reports/Snapshots
remain available. Active mutations prevent mode changes. This is an application
restriction and does not change OS permissions or protect against other programs.

### Virtual File System

Create and edit a folder tree and text files in memory without changing real files.
Save and reopen the structure as JSON, export it to a real folder, or stage its
contents in Plan. This workspace is useful for drafting a project layout before
creating it on disk.

### Plan

Take a Snapshot of a folder, stage creates, copies, moves, renames and deletions,
and inspect the proposed structure and conflicts before applying them. Batch Rename
and organization rules help prepare groups of changes. Application records support
Rollback, Undo and interrupted-work recovery.

### Folder comparison and analysis

Compare two folders and prepare one-way or bidirectional synchronization with
conflict review. Explore disk usage through folder totals, a Treemap and large-file
lists, or review duplicate files and stage selected cleanup operations in Plan.

### Exports and workspace preferences

Preview, copy or export folder trees as TXT, Markdown or JSON. Browse operation
and recovery history and export reports as JSON, CSV or HTML. English/Korean UI,
light/dark/system themes, saved panel layouts and quick commands support everyday use.

## Usage

### Browse files or draft a structure

Open a folder in **Real** to navigate, search and preview its contents. Use **Virtual**
to build a separate tree, save it as JSON and export it when ready.
**Ctrl+1 / Ctrl+2 / Ctrl+3** switches between Real, Virtual and Plan.

### Plan a group of changes

1. In **Plan**, choose **Import Snapshot** and select the folder to organize.
   The Snapshot records its structure and metadata for planning.
2. Add new files/folders, renames, copies, moves or deletions to the operation list.
   These are staged changes; the original files remain unchanged at this point.
3. Open **Preview Structure** to compare the original tree with the proposed result.
4. Run **Diff / Simulate** to review conflicts, dependencies and operation details.
5. Choose **Apply All**, review the confirmation and apply the planned changes.
6. For a completed Plan, use **Undo Last Apply** when available. Use
   **Recover Interrupted Plan** to review and recover unfinished work.

Snapshots describe file metadata rather than storing file-content backups.
Saved Virtual trees, Snapshots and Plans can be reopened for later work; detailed
workspace and recovery behavior is covered in the usage guide.

## Getting Started

### Run from source

Use Python 3.12 or newer. From the repository folder:

```sh
python -m pip install -r requirements.txt
python main.py
```

### Build the Windows application

On Windows, use 64-bit Python 3.12 or newer available as `python`, and run:

```powershell
.\build_windows.bat
```

The BAT installs build dependencies into the current Python environment, builds
`dist/FileTreeViewer/FileTreeViewer.exe`, verifies startup and relocation, and writes
`release/FileTreeViewer-1.0.0-windows-x64.zip` with `SHA256SUMS`. It then verifies the
extracted ZIP. Run the EXE from the fully extracted program folder;
keep `_internal/` and the other program files together. The built application
includes Python and Qt and is created locally from this repository's source code.

Settings and operation history live in `data/` beside the EXE. Preserve that folder
when updating or moving a built copy; saved Snapshots and Plans remain at the paths
you selected. The portable guide covers data locations and migration.

## Documentation

- [Desktop usage](docs/usage.md) — workspace controls, search, comparisons, synchronization, analysis and Plan workflows.
- [Portable execution and data](docs/portable.md) — building and running the Windows folder, settings, updates and data migration.

## Verification

`python scripts/verify_enhancements.py` checks localized command identity and
history migration, image viewing, dual-pane navigation/transfers/Undo, filters,
read-only enforcement, streaming hashes and existing Plan/synchronization behavior.
All fixtures live in disposable directories. [CI](https://github.com/Koreapanda4444/File-tree-viewer/actions/workflows/ci.yml)
runs on Windows and Linux; [Build Windows](https://github.com/Koreapanda4444/File-tree-viewer/actions/workflows/build-windows.yml)
verifies the actual x64 executable and ZIP. Successful build artifacts contain the
portable ZIP and SHA-256 checksum (14-day retention). No release or tag is created.

The additional `python scripts/verify_exploration.py` suite covers ZIP safety,
Quick Look switching/shortcuts and folder inspection/cache behavior using isolated
temporary fixtures. CI runs both suites on Windows and Linux. Portable EXE and ZIP
checks also exercise ZIP previews/extraction, text/image/Hex/PDF Quick Look and
folder totals inside the packaged application. Builds do not publish a Release or tag.

Tree UX checks run with `python scripts/verify_tree_navigation.py`, covering
layout, path reveal, large-tree budgets, cancellation,
cache/summary consistency and theme checks. The Windows packaging smoke also exercises
tree layouts, bounded expansion, nested reveal, dual-pane trees and structure summaries.

`python scripts/verify_final_enhancements.py` adds comparison hierarchy, search-tree,
clipboard/drop, progress, retry, cancellation and large-selection checks. The three
existing suites retain all 63 tests. Native Explorer GUI interactions remain separate
manual checks; passing automated tests does not certify those interactions.
