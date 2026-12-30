# Worked example and acceptance checks

[Graphy](../../README.md) / [Model](model.md) / [Worker protocol](worker.md)

**Review question** — What happens if a scientist excludes an observation, then undoes the edit while Python is still calculating?

## Example project

The manifest below illustrates a future end-to-end workflow. Phase 1 needs only the raw data node in the UI and test doubles for downstream nodes.

```json
{
  "formatVersion": 1,
  "projectId": "experiment-1",
  "title": "Treatment response",
  "revision": "18",
  "nodes": [
    {
      "id": "measurements",
      "title": "Response",
      "inputs": [],
      "payload": {
        "kind": "data",
        "table": {
          "storageId": "block-set-1",
          "rowCount": 3,
          "schema": {
            "kind": "column",
            "columns": [
              { "id": "control", "title": "Control" },
              { "id": "treated", "title": "Treated" }
            ]
          }
        }
      }
    },
    {
      "id": "stats",
      "title": "Descriptive statistics",
      "inputs": [{ "slot": "sample", "source": "measurements", "output": [] }],
      "payload": { "kind": "analysis", "definition": "describe-1" }
    },
    {
      "id": "summary-result",
      "title": "Summary",
      "inputs": [{ "slot": "analysis", "source": "stats", "output": [] }],
      "payload": { "kind": "result", "tab": "summary" }
    },
    {
      "id": "plot",
      "title": "Response by treatment",
      "inputs": [
        { "slot": "points", "source": "measurements", "output": [] },
        { "slot": "label", "source": "summary-result", "output": ["scalars", "control", "mean"] }
      ],
      "payload": { "kind": "graph", "definition": "scatter-1" }
    },
    {
      "id": "page",
      "title": "Figure 1",
      "inputs": [{ "slot": "panelA", "source": "plot", "output": [] }],
      "payload": { "kind": "layout", "definition": "figure-1" }
    }
  ]
}
```

The referenced definitions select the worker's `column.describe` configuration, a scatter graph with the Control mean as a label, and a single-panel figure. These definitions are stored separately. An unrelated Info sheet would receive no invalidation from this edit.

### Stored inputs at revision 18

| Row ID | Control | Excluded | Treated | Excluded |
| --- | ---: | --- | ---: | --- |
| r1 | 10 | false | 15 | false |
| r2 | 30 | true | 17 | false |
| r3 | 14 | false | null | false |

The excluded 30 remains visible with strikethrough. The blank Treated cell stays missing. The descriptive analysis uses independent available observations per column.

### Expected sequence

| Event | Observable outcome |
| --- | --- |
| At revision 17 all three Control values are included | Control mean is 18 and Treated mean is 16. |
| Exclude Control r2 | Revision 18 commits. Job 31 runs with generation 9. The affected graph and figure are pending. |
| If job 31 completes before undo | Control mean becomes 12 with N = 2. The graph label and figure update together after their dependencies are ready. |
| Instead, undo while job 31 is running | Revision 19 restores 30 as included. Generation 10 supersedes generation 9. A late reply for job 31 must never change the label. |
| Current work completes | Control mean is 18 with N = 3. Treated remains 16 with N = 2. |
| Redo | Revision 20 excludes the same stored value. A fresh generation returns the Control mean to 12. |

## Other raw table examples

These are alternative `DataTable` payloads for the first slice.

```json
{
  "storageId": "xy-1",
  "rowCount": 4,
  "schema": {
    "kind": "xy",
    "x": { "id": "time", "title": "Time (s)", "scale": "elapsed" },
    "y": [
      { "id": "signal", "title": "Signal", "values": { "mode": "replicates", "count": 3 } }
    ]
  }
}
```

```json
{
  "storageId": "grouped-1",
  "rowCount": 2,
  "schema": {
    "kind": "grouped",
    "rowFactor": { "id": "dose", "title": "Dose" },
    "groups": [
      { "id": "vehicle", "title": "Vehicle", "values": { "mode": "replicates", "count": 2 } },
      { "id": "drug", "title": "Drug", "values": { "mode": "replicates", "count": 2 } }
    ]
  }
}
```

## Phase 1 acceptance

Run these checks before opening the next implementation phase. They describe future tests.

| Area | Pass condition |
| --- | --- |
| Native shell | Launch offline on Windows x64. Show all five Navigator families and create XY, Column and Grouped tables. |
| Contract | Round-trip all three examples through Rust and the strict TypeScript client. Reject unsupported modes, duplicate IDs, dangling inputs and a staged cycle without changing state. |
| Grid | Navigate across offscreen cells with the keyboard. Paste and copy rectangular TSV including blanks, trailing fields, CRLF and decimal zeros. A bad field reports its location and leaves the entire destination unchanged. |
| History | Ctrl+E toggles an observation while retaining the number. Undo and redo restore data, flags and any rows added by a paste in one operation. Plain TSV copies the raw values without exclusion metadata. |
| Scheduler | Using a delayed fake worker, exercise both completion orders above, a diamond dependency, independent branches, failure recovery and closing during work. No stale result may become current. |
| Scale | Benchmark a dense 16,777,216-cell table and a separate sparse 2,048 × 512 header case. Record hardware, resident memory, visible tile count, scroll frame times and edit-to-paint p95. Verify work scales with the viewport and changed chunks. |

**Approval boundary** — Approving this design authorizes the first slice described above. Python statistics, vector graphs, other schemas and publication workflows each have their own later implementation and verification stage.

## Phase 5 acceptance · Windows Office and Prism

See [Office interoperability](office.md) for format limits, transfer paths, fixtures and the two-computer protocol. Treat these as pending requirements.

- [ ] For each XY, Column and Grouped graph, export one graph and its upstream dependencies. Open the PZFX in Prism 10 and verify the graph, source tables, exclusions, analysis settings and recalculated values.
- [ ] **Send to PowerPoint** embeds a native object on the active slide. After deleting temporary inputs, a second Windows computer with Prism 10 and no Graphy can open it by double-clicking.
- [ ] Ordinary **Ctrl+C / Ctrl+V** to PowerPoint and Word preserves the EMF preview and a native Prism object. Test default paste independently of Paste Special.
- [ ] Demonstrate the sender-without-Prism case separately. An EMF-only or Package fallback is recorded as degraded functionality and cannot satisfy native editing.
- [ ] Verify a data edit updates the graph after save, close and reopen. Check the original Graphy project remains unchanged.
