# Portable execution

English | [한국어](ko/portable.md)

## Run

1. Use the complete built `dist/FileTreeViewer/` folder or a program folder you received.
2. Run `FileTreeViewer/FileTreeViewer.exe`.
3. Keep `_internal/` beside the EXE. No Python installation is required.

Use a writable Windows x64 folder. Move the whole program folder if it is read-only.
Do not run inside the ZIP or copy only the executable.

## Settings and language

**Settings → Preferences** selects English/Korean and Light/Dark/System themes.
Language changes apply immediately to open windows; no restart is needed. Choose
**OK** to save the selection, or **Cancel** to restore the previous language.

- `data/settings/preferences.ini`: settings, window/panel layout, favorites and recent locations.
- `data/history/operation-history.sqlite3`: operation-history index.
- Saved Virtual trees, Snapshots, Plans and reports: the locations you selected.

Only needed data folders are created during use. The history index is separate from
recovery backups. Snapshots store metadata, not file contents.

## Updates and relocation

Close the app and finish all work first.

- To move, copy the whole `FileTreeViewer` folder, including `data` and `_internal`.
- To update, prepare the new program in a separate folder and copy the old `data` into it.
  Keep the previous folder until the new copy is verified. Do not copy an active database.
- Check that saved paths and drive letters exist on the destination PC. Moving the app
  does not rewrite external file, Snapshot or Plan paths.
- Keep each target root's `.file-tree-viewer/transactions` and other recovery data in
  place. Multi-root synchronization recovery requires every participating drive.

## Import previous data

If legacy settings or history are found, the app offers to copy them on first startup.
You can also use **Settings → Import Previous Data**.

Original data is preserved. Only preferences missing from the portable settings are
copied; an existing portable history database is neither overwritten nor merged.
Restart after importing. On failure, check write permissions and retry; the original
remains available.

## File changes and recovery

Real manages actual files. Virtual edits in-memory data until export. In Plan, prepare
a Snapshot and changes, then review Diff, conflicts and previews before applying.
Keep separate backups for important files.

Plan and synchronization Journals, Mutation logs, backups and locks stay under each
target root's `.file-tree-viewer`. Removing them can prevent Undo or interrupted
recovery. External modifications or unavailable drives block unsafe recovery while
preserving the data. Recycle-bin deletion is outside Real Undo.

## Create a Windows executable

On Windows with 64-bit Python 3.12 or newer available as `python`, run the repository BAT:

```powershell
.\build_windows.bat
```

It installs the required dependencies into the current Python environment and creates
`dist/FileTreeViewer/FileTreeViewer.exe`. The complete folder, including `_internal/`,
is the result. The BAT also verifies the EXE, produces the portable ZIP and SHA256SUMS in `release/`, and verifies a fully extracted copy. No installer, Release or tag is created.

## Distribution verification

The build writes `release/FileTreeViewer-1.0.0-windows-x64.zip` and `SHA256SUMS`.
The ZIP contains the application/runtime and both portable guides, never personal
`data/` or development tests. Verification uses disposable copies with Unicode and
space-containing paths, both languages, dual-pane/read-only startup, unrelated CWD,
relocated settings/history, checksum/ZIP validation and an extracted-EXE startup.

Source regression checks run with `python scripts/verify_enhancements.py`. Actual
network shares, device removal/power loss, native Windows drag interaction and
multiple physical monitor DPI configurations require environment-specific checks.


ZIP browsing/extraction, Quick Look text/image/Hex/PDF decoding and background folder totals are also exercised inside the packaged EXE during `--verify-startup`. Run `python scripts/verify_exploration.py` alongside the existing regression suite for source checks. ZIP extraction requires a new output folder and is blocked in read-only mode; PDF previews show only the first page. See the usage guide for size limits and cache freshness.


The packaged startup check also runs Tree Focus/Explorer/Compact, nested path reveal, bounded expansion, preserved dual-pane trees and the shared structure summary. Source tree UX checks are in `scripts/verify_tree_navigation.py`; both existing regression suites remain enabled.
