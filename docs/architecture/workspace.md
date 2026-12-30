# Repository and runtime

[Graphy](../../README.md) / Architecture proposal

**Decision for review** — Rust owns one project session per open document. A command changes the session atomically. React renders the visible slice of the session. A bundled Python process receives immutable snapshots for scientific computation.

## Proposed repository

The paths below are a plan. Create each component when its first workflow needs it.

| Path | Responsibility | First phase |
| --- | --- | --- |
| `Cargo.toml`, `Cargo.lock` | Rust workspace for the desktop shell and engine crates | 1 |
| `apps/desktop/` | React 19, strict TypeScript, Vite, Tailwind and frontend package lock | 1 |
| `apps/desktop/src/{navigator,grid,session,bridge}/` | Sheet tree, Canvas2D grid, transient window state and typed Tauri client | 1 |
| `apps/desktop/src-tauri/` | Tauri v2 windows, menus, scoped commands, events and native integration | 1 |
| `crates/document/` | Domain types, table rules, commands, inverse edits and version checks | 1 |
| `crates/store/` | Row index, Arrow blocks, sparse exclusions and viewport reads | 1 |
| `crates/engine/` | Session coordinator, cycle checks, invalidation and scheduling | 1 |
| `contracts/` | Generated TypeScript declarations, serialized fixtures and compatibility checks | 1 |
| `tests/desktop/` | Keyboard, clipboard and end-to-end project tests on both target platforms | 1 |
| `crates/compute/` | Worker supervision, protocol negotiation, framing and cancellation | 2 |
| `sidecar/python/{pyproject.toml,src/graphy_worker/,tests/}` | Locked Python 3.12 environment, transport adapter, pure analyses and pytest references | 2 |
| `apps/desktop/src/graphs/` | Selectable SVG objects, Canvas2D viewport, inspector and constant bindings | 3 |
| `apps/desktop/src/layouts/`, `crates/archive/`, `crates/export/` | Page composition, project ZIPs, import, native clipboard and print jobs | 5 |

Phase 4 extends the document, analysis and graph modules with additional schemas, wrangling and simulation. The table above deliberately assigns no new application shell to this stage.

## Ownership and data flow

```mermaid
flowchart TD
    UI["React window"] -->|Commands and viewport requests| Shell["Tauri adapter"]
    Shell --> Engine["Rust project session"]
    Engine --> Doc["Document and history"]
    Engine --> Store["Arrow blocks"]
    Engine --> Queue["Dependency scheduler"]
    Queue -->|Immutable inputs| Worker["Python worker"]
    Worker -->|Proposed results| Engine
    Engine -->|Changes and tile responses| Shell
    Shell -->|Window scoped updates| UI
```

The document crate has no Tauri or Python dependency. The engine consumes a compute interface. Phase 1 tests can use a controllable fake executor, so no interpreter is needed to validate scheduling. Later, the Rust adapter launches only the bundled executable. Ship the runtime, native dependencies and locked scientific packages for Windows x64 and both macOS architectures. Test signed bundles offline on each architecture, including Apple Silicon and Intel. See [Tauri's sidecar packaging guide](https://v2.tauri.app/develop/sidecar/).

### Window boundary

| Operation | Request | Reply or event |
| --- | --- | --- |
| Open session | Native window context and project ID | Session token, current revision, sheet summaries and capabilities |
| Read viewport | Token, table ID, expected table version, row and physical column ranges | Versioned values, row IDs, headers, validity and exclusions for that rectangle |
| Apply edit | Token, unique command ID, base revision, typed edit | New revision and affected node IDs, or a structured rejection with invalid coordinates |
| Undo or redo | Token, command ID and base revision | Same commit protocol as edits |
| Receive changes | Subscription scoped to the owning window | Revision, changed rectangles and per-node status with generation |

Bind the token to its originating window. Reject stale writes, deduplicate retried command IDs within a session and refresh summaries after any gap in revisions. Ignore outdated tile replies. Status changes can arrive without document edits, so compare node generations too. The webview never receives an unrestricted filesystem or process launcher.

### One edit, one transaction

1. Parse the paste or edit against the destination schema on a background task. Resolve row IDs and physical columns. Reject the entire paste on invalid fields or overflow, with the original clipboard coordinates.
2. Stage changed blocks, validate references and test proposed edges for cycles. Recheck the base revision on the session's serialized commit queue. If it changed during staging, discard the staged edit and request a refresh.
3. Swap in the new block references and document together. Record a reversible patch and advance the revision. Undo and redo are new commits with increasing revisions. A fresh edit clears redo.
4. Walk reverse dependencies once. Increment a runtime generation for each affected node, mark descendants dirty and cancel obsolete work. Publish the changed rectangles immediately.
5. Schedule ready nodes in topological order on bounded background queues. Coalesce pending edits per node. A join waits for every required parent to be current. An error blocks dependent nodes while unrelated branches continue.
6. Accept a completion only for the current session, node, generation, input versions and job ID. Commit all tabs and scalar outputs together. Release newly ready dependents. Retain any earlier result as visibly stale and exclude it from exports and new calculations.

Closing a project invalidates its session token. Reopening allocates a new one even when the project ID matches. File operations, worker I/O and export rendering stay off the UI and main event threads. Plan recovery around a background append-only journal of committed patches, checkpointed against a project snapshot. Acknowledge durability only after flush. Full archive handling belongs to Phase 5.

### Keeping the grid responsive

Use a canvas for visible cells and a small overscan area, an accessible focus model and a single native text input over the edited cell. Map both scroll axes to logical offsets. Request only the visible header and data tiles. Keep the viewport, selection, zoom, dialog state and in-progress text in the window.

Use immutable Arrow arrays in row chunks per physical column, allocating populated chunks only. Maintain a separate row order index and exclusion bitmap. Batch related edits before replacing a chunk. Reuse unchanged buffers in snapshots and history, bound the tile cache by bytes, and benchmark retained history memory. A million potential replicate columns must never imply a million live arrays or DOM elements. See the [schema limits](model.md#table-rules) and [verification plan](review.md#phase-1-acceptance).
