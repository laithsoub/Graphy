# Phase 5 · Editable Prism objects in Windows Office

[Handover](../../HANDOVER.md) · [Acceptance checklist](review.md#phase-5-acceptance--windows-office-and-prism)

**0.5.0 status** — Graphy renders an EMF and supplies it to the Windows clipboard with SVG and PDF alternatives. The PowerPoint action embeds the EMF as a picture on the active slide. Settings includes a local Prism registration diagnostic. The separate PZFX writer exports one source table. Native OLE storage and editable Prism graphs remain open. The following sections describe the target behavior and required tests.

## Recipient experience

A supervisor receives only a PPTX or DOCX file. On a separate Windows computer with GraphPad Prism 10 installed and Graphy absent, the supervisor double-clicks the visible graph. Prism opens the matching editable graph, source tables and analysis settings. Editing a measurement updates the graph. Changes persist in the Office file without any connection to the sender's files.

## Interchange boundary

GraphPad [describes how to use a Prism-authored template](https://www.graphpad.com/support/faq/prism-integrated-saves-prism-files-instruments/). PZFX exposes data and Info sheets as XML. The graph and analysis definitions occupy a separate Prism-specific portion. GraphPad's [published schema resources](https://www.graphpad.com/support/faq/prism-xml-style-sheet-and-schema-that-define-the-pzfx-format/) cover earlier versions. XML schema validation alone cannot establish that Prism 10 can reconstruct an arbitrary new graph.

Keep unrestricted graph export as an open requirement. Start with a separate, explicitly supported mapping for each known template and data shape. Preserve native definitions unchanged. Do not invent a binary layout, assume a format based solely on a file extension or silently substitute a different model. When the source analysis is unsupported, explain which mapping is missing.

### Minimal project and vector preview

1. Freeze the selected graph revision. Traverse the validated DAG upstream, including linked constants, result tabs, analysis definitions and source tables. Deduplicate shared ancestors. Reject stale or failed results. Do not include unrelated experiments, worksheets or notes.
2. Select a vetted **single-graph** template matching all required settings, data types, replicate structure and relationships. Replace its data and exposed constants through a bounded XML parser with external entities and DTD loading disabled. Reject unexpected automation scripts. Preserve IDs, decimal values, nulls and exclusions. Use only templates whose remaining content is known safe to share.
3. Validate against the applicable schema and compare the reopened Prism graph, tables, parameters and recomputed outputs against the original. Record which settings could be round-tripped. A data-only file is a separate export option.
4. Render Graphy's scene at the same physical size into an enhanced metafile. Preserve vector curves, markers, clipping, axes, error bars and text. Test axis breaks, missing points, fonts, transparency and magnification. Maintain dimensions in Office points and OLE HIMETRIC units. Verify the preview corresponds to the same snapshot as the object.

## Windows transfer paths

Run COM on a dedicated single-threaded apartment with a message pump and bounded requests. Keep file operations off the UI thread. Scope automation to the active user-selected document. Never change Office security policies or register arbitrary classes.

### Send to PowerPoint

- Expose **Send to PowerPoint** on a graph toolbar after graph support exists. Write a uniquely named temporary PZFX in the current user's private temp folder. Attach to the running PowerPoint instance. Require an active presentation and editable slide.
- Try [Shapes.AddOLEObject](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.shapes.addoleobject) on the active slide with FileName pointing to the project, Link false and DisplayAsIcon false. Omit ClassName when specifying FileName. Inspect the returned shape type, class and embedding relationship. A generic Package or linked object does not meet the native goal.
- Test the [Prism Copy scripting approach](https://www.graphpad.com/support/faq/how-to-put-a-prism-object-into-word-or-powerpoint-or-excel-via-scripting/) with a licensed local Prism installation. Use [Shapes.PasteSpecial](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.shapes.pastespecial) requesting the native OLE format when available. Verify the result just as for file insertion.
- AddOLEObject has no custom preview argument. Verify the OLE server's presentation or a supported presentation-cache update. A separate picture overlay would intercept double-clicks. If EMF preview replacement is unavailable, report the limitation and retain the working editable object only with accurate status.
- Remove temporary files once Office has embedded the content. Clean up only objects created by the failed operation. Never save, close or send the presentation automatically. Verify reopening after removing all temporary inputs.

### Native clipboard and Word

On a graph selection, use an [OLE IDataObject and OleSetClipboard](https://learn.microsoft.com/en-us/windows/win32/api/ole2/nf-ole2-olesetclipboard). Keep table copy as TSV. Offer the formats together and keep their backing media alive until ownership is released or safely flushed.

| Format | Required evidence |
| --- | --- |
| Embedded Object or Embed Source | Genuine compatible structured storage via TYMED_ISTORAGE, loadable by the Prism OLE server |
| Object Descriptor | Consistent class, content aspect, dimensions and descriptive metadata in TYMED_HGLOBAL |
| CF_ENHMETAFILE | Matching enhanced metafile via TYMED_ENHMF, usable as a vector preview |

The [object descriptor](https://learn.microsoft.com/en-us/windows/win32/api/oleidl/ns-oleidl-objectdescriptor) describes the object. The server must still be able to [load its storage](https://learn.microsoft.com/en-us/windows/win32/api/objidl/nf-objidl-ipersiststorage-load). A CLSID and raw PZFX bytes are insufficient evidence of this. Compare with a legitimate Prism-generated reference object. Never label generic storage as a verified Prism object.

### Settings and fallback

Support automatic discovery of the locally registered Prism ProgID and CLSID, read-only diagnostics and a validated target preference for known versions. Keep the setting local. Never execute a class provided by an imported project. Record the observed Prism and Office versions and bitness. A manually configured identifier cannot install a missing OLE server.

Without local Prism, test a validated single-graph template and any vendor-supported object creation mechanism. If unavailable, explicitly offer **EMF picture** or **Packaged project** where supported. The package may require a separate open action or may be blocked by Office. Keep native editing marked unsupported until a real recipient round trip passes.

## Verification matrix

Use synthetic examples with no confidential data. For each of XY, Column and Grouped, collect a matching Prism 10 PZFX, a native Prism-created PowerPoint reference, and a Word reference. Include at least one exclusion, a blank, a zero, known analysis parameters, and a uniquely named unrelated sheet that must be absent from the transferred project.

| Sender | Transfer | Recipient test |
| --- | --- | --- |
| Windows with Prism | Active-slide insertion | Reopen PPTX on a second PC and edit the embedded graph |
| Windows with Prism | Default clipboard paste | Repeat independently in PowerPoint and Word |
| Windows without Prism | Both transfer mechanisms | Record native object, package, picture or failure separately |
| Windows with multiple registered versions | Automatic and configured selection | Check the actual server class and recipient version |
| Any supported sender | Missing slide, busy clipboard, blocked OLE, unsupported model | Clear diagnostic, no unrelated changes or leaked files |

Check the saved Office package for an internal embedding relationship, a preview belonging to the same object and no external source dependency. Delete the temporary project, close Graphy and move only the Office file. Repeat after editing the data in Prism. Record the document type, transfer path, exact software versions, editable source data, settings, preview quality and failure messages. A static package check cannot prove activation. [GraphPad's OLE troubleshooting guide](https://www.graphpad.com/support/faqid/1171/) explains why default paste and Paste Special must be tested separately.
