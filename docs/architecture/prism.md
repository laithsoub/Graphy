# Prism files

| File | Open | Save |
| --- | --- | --- |
| `.prism`, `.prismt` (Prism 10 and later) | Tables, notes, exclusions and analysis settings | No |
| `.pzfx`, `.xml` (Prism 5 and later) | Tables, notes and exclusions | Tables, notes and exclusions |
| `.pzf`, `.pzt` (old binary) | No | No |

Files are recognised by content, not by name.

**Why `.prism` cannot be written.** Prism seals each data table with a private check value. Graphy does not imitate it. Use `.pzfx`, which Prism opens and can save as `.prism`.

**Why `.pzf` cannot be read.** The format is binary and unpublished. Graphy explains how to convert the file in Prism.

**Graphs and layouts** are private to Prism. Graphy counts them in the import notes and leaves them out.

## Analyses

`.prism` files store the settings of each analysis. [prism_analyses.rs](../../crates/engine/src/prism_analyses.rs) recreates an analysis only when every setting has an exact match, then computes it with Graphy's own code. Anything else is listed in the **Import notes** sheet with the reason. Not recreated: analyses of several tables or of other results, one-tailed tests (Prism picks the direction from the data), and data transforms.

## Column tests on XY and Grouped tables

Graphy follows Prism. With several rows, each row's average counts once. With one row, the replicates are the values.

## Tests

[exchange_tests.rs](../../crates/engine/src/exchange_tests.rs) builds Prism files from scratch and sends all eight table types through `.pzfx` and back. [files_ui.py](../../tests/desktop/files_ui.py) covers the same path in the interface. No file written by Graphy has been opened in a licensed copy of Prism yet.
