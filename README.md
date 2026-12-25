# File Tree Viewer

English | [한국어](README.ko.md)

## Overview

File Tree Viewer is a Python and PySide6 Windows application for exploring and
managing file-system trees. Its three workspaces combine a real file explorer
(**Real**), a virtual folder-tree editor (**Virtual**) and a Snapshot-based change
planner (**Plan**). Manage files directly, sketch a directory structure independently,
or prepare changes and inspect the result before applying them to disk.

## Features

### Real File System

Browse folders through tabs, breadcrumbs, favorites and an editable address bar,
with Details, List and Large Icons views. Create, copy, move, rename and delete
selected files or folders, with session Undo for supported operations.

Optional **Dual pane** mode provides independent paths, navigation histories,
sorting, views and filters. Copy or move selections to the opposite pane, swap
paths, open the same path in both panes, or drag files between them. **F6** focuses
the other pane; **Ctrl+Shift+D** toggles the mode.

### Virtual File System

Create and edit a folder tree and text files in memory without changing real files.
Save and reopen the structure as JSON, export it to a real folder, or stage its
contents in Plan. This workspace is useful for drafting a project layout before
creating it on disk.

### Plan and Snapshots

Take, save and reopen a folder Snapshot, then stage creates, copies, moves, renames
and deletions. Inspect the proposed structure, Diff and conflicts before applying
changes. Batch Rename and organization rules help prepare groups of operations.
Application records support Rollback, Undo and interrupted-work recovery.
Snapshots record structure and metadata rather than file-content backups.

### Tree-centered navigation

Choose **Tree Focus**, **Explorer** or **Compact** from the Real layout selector
or **View → Explorer layout**. Switching layouts preserves the selection and
navigation state. Both panes retain their own tree visibility and layout;
switching out of dual-pane mode restores the previous single-pane layout.

**Tree actions** expands a selected folder to a bounded depth, collapses loaded
subtrees or reveals the selected path. Nested path lookup expands ancestors without
changing the explorer root. Folder selection updates the adjacent listing, with a
persistent path label and shared selection. **Show structure summary…** shows
file/folder counts, depth, bytes and leading extensions on request.

**Files** holds common file operations. **Workspace** groups exploration, Plan/design,
comparison/analysis and history/recovery tools. See the
[tree navigation guide](docs/usage.md#tree-focused-navigation) for scope and limits.

### Search and current-folder filters

Search file names or contents and switch between **List results** and **Tree results**.
The tree preserves directory hierarchy and shows match counts in parent folders.
Matched files retain preview and file commands; ancestor paths shown only for context
cannot be used for file changes. Search tools include regular expressions, wildcards,
filters, cancellation, presets, history and JSON/CSV export.

Current-folder filters limit names, extensions and file/folder types without a
recursive search. They cover the complete directory, including entries not yet
paged onto the screen. Each pane has independent filters, with a choice to keep
them when navigating to another folder.

### Previews, Quick Look and file hashes

Preview text, images and binary data, edit text, compare text files and inspect
file metadata. Image previews support zoom buttons, wheel zoom, 100%, fit,
scroll/drag panning and a separate read-only window. Very large images use a
bounded decoded preview.

Press **Space** while a Real file view has focus for **Quick Look**. Use arrow keys
for previous/next files and Space or Esc to close. Text, images, Hex and a bounded
first-page PDF preview are read-only. Text inputs keep their normal Space behavior.
Both explorer panes are supported.

**Workspace → Compare and analyze → File Hash — SHA-256** or a file's context menu
calculates a streaming hash, compares it with an entered hash or another file, and
supports cancellation and copying. Source changes are checked before accepting a result.

### Folder comparison, synchronization and analysis

Compare two folders and prepare one-way or bidirectional synchronization with
conflict review. **Tree comparison…** in Snapshot comparison, folder comparison
and Plan Diff shows hierarchical changes with status/path filters and before/after
details. Deleted entries and structural ancestors are read-only; metadata equality
and move/rename candidates remain distinct from verified SHA-256 results.

Right-click a folder and choose **Calculate folder size…**, or use the Workspace
command for the current folder. Background inspection reports logical/unique bytes,
available allocated blocks, file/folder counts and partial results. Explicitly
calculated totals also appear in Details and Size. A bounded, short-lived cache
avoids repeated scans; **Recalculate** requests current data.

Explore disk usage through folder totals, a Treemap and large-file lists, or review
duplicate files and stage selected cleanup operations in Plan.

### ZIP archive browsing

Double-click a ZIP in Real or choose **Workspace → Explore → Browse ZIP…** to browse
its read-only folder tree, metadata and bounded previews without unpacking the whole
archive. Extract selected files, folders or the whole archive into a **new output
folder**, with progress and cancellation. Existing outputs are preserved;
extraction is blocked in read-only mode.

See the [ZIP usage guide](docs/usage.md#zip-archive-explorer) for limits.

### File operations and Windows integration

**Last Operation** shows successes, failures, skipped/cancelled items and conflicts,
with measured bytes, current paths and estimates when available. Retry eligible
failed regular-file copies or moves after fresh source/destination checks and a
conflict-policy review.
Plan and synchronization retain their transaction recovery workflows.

Exchange real files with Windows Explorer through the clipboard and drag/drop.
Open files with their default application or choose **Open With…**. File transfers
retain conflict handling and supported Undo; path, access and device errors provide
an explanation. See the [desktop integration limits](docs/usage.md#desktop-integration-limits)
for supported transfers and restrictions.

### Read-only browsing

The header's **Read-only mode** button blocks actual file changes through Real,
Plan Apply, synchronization, Undo, recovery and Virtual export. Browsing, search,
comparison, analysis, hash calculation, staging and saving new reports/Snapshots
remain available. Active mutations prevent mode changes. This is an application
restriction and does not change OS permissions or protect against other programs.

### Exports and workspace preferences

Preview, copy or export folder trees as TXT, Markdown or JSON. Browse operation
and recovery history and export reports as JSON, CSV or HTML. English/Korean UI with immediate language switching,
light/dark/system themes and saved panel layouts support everyday use.
**Ctrl+P** opens quick commands with favorites and recent-command history.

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

Saved Virtual trees, Snapshots and Plans can be reopened for later work. See the
[usage guide](docs/usage.md) for detailed controls and recovery behavior.

## Getting Started

### Run from source

Use Python 3.12 or newer. From the repository folder:

```sh
python -m pip install -r requirements.txt
python main.py
```

### Build the Windows application

On Windows, use 64-bit Python 3.12 or newer available as `python`. From the
repository folder, run:

```powershell
.\build_windows.bat
```

The BAT installs build dependencies into the current Python environment and creates:

- `dist/FileTreeViewer/FileTreeViewer.exe` — the Windows executable and its program folder.
- `release/FileTreeViewer-1.0.0-windows-x64.zip` — the portable program folder as a ZIP.
- `release/SHA256SUMS` — the ZIP's SHA-256 checksum.

Build the application locally from this repository's source code. Run the EXE from
`dist/FileTreeViewer/` or fully extract the ZIP and run `FileTreeViewer/FileTreeViewer.exe`.
Keep `_internal/` and all other program files beside the EXE; do not copy only the
executable or run it inside the ZIP. The built application includes Python and Qt,
so no separate Python installation is needed to run it. Use a writable program folder.

Settings and operation history live in `data/` beside the EXE. Preserve that folder
when updating or moving a built copy; saved Snapshots and Plans remain at the paths
you selected. The portable guide covers data locations and migration.

## Documentation

- [Desktop usage](docs/usage.md) — workspace controls, search, comparisons, synchronization, analysis and Plan workflows.
- [Portable execution and data](docs/portable.md) — building and running the Windows folder, settings, updates and data migration.
- [Performance measurements](docs/performance.md) — measured large-folder behavior and its limits.
