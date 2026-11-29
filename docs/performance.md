# Explorer performance measurements

English | [한국어](ko/performance.md)

These are observations on one shared Linux runner, not guarantees for every disk,
Windows Explorer session or workload. No filesystem/path validation was removed.
The comparison uses baseline `1a5ee7c` and the optimized implementation recorded by
`4cc9bf4`, with the same version-2 harness and inputs. The two runs were sequential;
there was no simultaneous baseline/optimized run. The runner was not CPU-pinned.
Small differences should be treated as noise. Directory initial time is the median
of three trials; the other entries are individual workload observations.

Environment: Linux 6.18.57 x86-64, glibc 2.41, Python 3.12.14, PySide6 6.12.0,
9 reported CPUs, offscreen Qt, temporary filesystem and warm OS cache. The input
contains 100,000 empty files in 100 folders, a separate 10,000-file directory,
and a separate 64-level chain. These metadata-heavy cases do not measure bulk
storage throughput or physical allocated capacity.

| Workload | Before | After |
| --- | ---: | ---: |
| Initial wide-folder page, median | 60.95 ms | 54.00 ms |
| Wide-folder name sort | 48.46 ms | 28.18 ms |
| 200 path lookups in 100,000 search results | 585.42 ms | 2.36 ms |
| Compare 100,000-file Snapshot with itself, retaining unchanged metadata | 5,092.32 ms | 2,433.47 ms |
| Ctrl+A in the 10,000-file folder, including page loading | 35,522.45 ms | 3,214.11 ms |
| Maximum UI heartbeat gap during that selection | 6,208.60 ms | 541.61 ms |
| Ten repeated selected-path queries | 4,181.12 ms | 0.19 ms |
| Dual-pane layout cycle | 5,164.38 ms | 392.37 ms |
| Refresh first page after the selection workload | 40,107.71 ms | 140.58 ms |
| Reveal the 64-level path | 349.68 ms | 332.19 ms |
| Insert 100,000 search results | 874.80 ms | 883.33 ms |
| Clear those search results | 2.56 ms | 5.77 ms |
| Process peak RSS across the complete harness | 133.95 MiB | 130.24 MiB |

The path index trades extra SQLite write work for indexed lookup. Inserts and
clears are not reported as improvements. Snapshot serialization avoids recursive
copies of immutable scalar/Path fields and reuses exactly equal before/after
encodings. The serialized metadata shape is unchanged. Tree projections stream
existing comparison cursors instead of rescanning increasing OFFSET pages.

Recent directory name inventories can be reused for two seconds only after checking
directory identity/times and readability; size/date sorting scans fresh metadata.
The proxy avoids sorting an already globally sorted index on the UI thread.
Selection paths are cached only until the selection/model changes. Ungrouped Details
uses uniform row heights, and Ctrl+A selects in bounded timer batches. The observed
541 ms maximum gap is a remaining limit, not a claim of uninterrupted responsiveness.
Grouped rows keep variable heights for headings and can be slower. Deep navigation,
native filesystem calls and arbitrary filesystem throughput were not substantially
redesigned. Native I/O can delay cancellation.

A separate projection microbenchmark used 30,000 sibling records. One thousand
`canFetchMore` readiness queries took 756.05 ms before the model count cache and
0.77 ms after it. This is a model-query benchmark, not end-to-end comparison time.
A fresh final projection build took 872.30 ms, published 258 rows initially and
retained 4,096 path-cache entries; its readiness probe took 0.63 ms. Projection
input is synthetic existing-result metadata and does not read those files.

Raw evidence:

- [Paired baseline](benchmarks/controlled-before-linux.json)
- [Paired optimized run](benchmarks/controlled-after-linux.json)
- [Projection before/after query probe](benchmarks/projection-readiness-linux.json)
- [Projection construction probe](benchmarks/projection-build-linux.json)
- [Initial exploratory baseline](benchmarks/baseline-linux.json), collected while
  initial regression work was also running; it is not used for the paired table.

Reproduce with the same installed dependencies and harness file in each checkout:

```bash
QT_QPA_PLATFORM=offscreen python scripts/benchmark_explorer.py --extended --entries 100000 --wide 10000 --repeats 3 --output measured.json
QT_QPA_PLATFORM=offscreen python scripts/benchmark_explorer.py --projection --entries 30000 --output projection.json
```

Copy the harness into the baseline checkout because that revision predates the
benchmark. The projection classes exist starting with the new comparison work;
its pre-optimization reference is `d9f7dfe`. Run the workloads serially and retain
machine/fixture metadata. Tests assert correctness, bounded state and cooperative
cancellation rather than fragile millisecond thresholds. No Windows performance
numbers are inferred from these Linux observations.
