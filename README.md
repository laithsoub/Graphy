# Graphy

Graphy is a proposed offline scientific desktop workspace for Windows x64 and macOS Universal. A project connects typed data tables, experiment notes, statistical results, graphs and publication layouts.

**Status · Design review** — This repository contains the architecture proposal. Implementation starts after Phase 1 approval. There is no runnable build yet.

## Start here

| Review question | Design |
| --- | --- |
| Which component owns edits, data and scheduling? | [Repository and runtime](docs/architecture/workspace.md) |
| What crosses the Rust and TypeScript boundary? | [ProjectDocument, DAGNode and DataTable](docs/architecture/model.md) |
| How does Python receive data and return results? | [Worker protocol](docs/architecture/worker.md) |
| What should happen when a scientist excludes a value? | [Worked example and acceptance checks](docs/architecture/review.md) |

## Proposed first slice

Create a Column table, paste measurements from Excel, exclude a point with **Ctrl+E**, then undo and redo the change. The grid must retain the measurement and its exclusion separately. The same edit path must support XY and Grouped tables with replicates.

Phase 1 covers the Tauri shell, Navigator, Rust dependency graph, Arrow storage, history and virtualized grid. The Python worker, analyses, plots, additional schemas and publishing tools follow in separately verified phases.
