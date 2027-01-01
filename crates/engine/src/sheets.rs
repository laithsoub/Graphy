//! Linked publication sheets and one-transaction graph/analysis copying.
use super::*;

pub(super) fn links(nodes: &[DagNode], p: &Payload) -> Fallible<Vec<Input>> {
    let mut inputs = Vec::new();
    match p {
        Payload::Info { notes, constants } => {
            if notes.len() > 1_000_000
                || constants.len() > 256
                || constants.iter().any(|(k, v)| {
                    k.trim().is_empty() || k.len() > 100 || k.contains(['{', '}']) || v.len() > 4096
                })
            {
                return Err(
                    "Use short, distinct keys without braces and up to 256 constants.".into(),
                );
            }
        }
        Payload::Layout {
            width,
            height,
            pages,
            panels,
            caption,
            info,
        } => {
            if ![width, height]
                .iter()
                .all(|v| (100.0..=4000.0).contains(*v))
                || !(1..=64).contains(pages)
                || panels.len() > 256
                || caption.len() > 2048
            {
                return Err(
                    "Choose a page size of 100–4,000 points, up to 64 pages and 256 panels.".into(),
                );
            }
            for (i, panel) in panels.iter().enumerate() {
                if panel.page >= *pages
                    || panel.width < 30.
                    || panel.height < 30.
                    || panel.x < 0.
                    || panel.y < 0.
                    || panel.x + panel.width > *width + 0.001
                    || panel.y + panel.height > *height + 0.001
                    || panel.label.len() > 100
                    || !nodes
                        .iter()
                        .any(|n| n.id == panel.graph && matches!(n.payload, Payload::Graph { .. }))
                {
                    return Err(format!(
                        "Check the graph and page bounds for panel {}.",
                        i + 1
                    ));
                }
                inputs.push(Input {
                    slot: format!("panel{i}"),
                    source: panel.graph.clone(),
                    output: vec![],
                });
            }
            if let Some(id) = info {
                if !nodes
                    .iter()
                    .any(|n| n.id == *id && matches!(n.payload, Payload::Info { .. }))
                {
                    return Err("Select an existing Info sheet.".into());
                }
                inputs.push(Input {
                    slot: "info".into(),
                    source: id.clone(),
                    output: vec![],
                });
            }
        }
        _ => return Err("Expected an Info or Layout sheet.".into()),
    }
    Ok(inputs)
}

impl Snapshot {
    fn fresh_id(&self, seq: &mut u64, prefix: &str) -> String {
        loop {
            *seq += 1;
            let id = format!("{prefix}{seq}");
            if !self.doc.nodes.iter().any(|n| n.id == id)
                && !self.definitions.contains_key(&format!("adef-{id}"))
                && !self.graph_definitions.contains_key(&format!("gdef-{id}"))
            {
                return id;
            }
        }
    }

    pub(super) fn put_sheet(
        &mut self,
        id: Option<String>,
        title: String,
        payload: Payload,
        seq: &mut u64,
    ) -> Fallible<String> {
        let inputs = links(&self.doc.nodes, &payload)?;
        let title = name(title)?;
        if let Some(id) = id {
            let n = self
                .doc
                .nodes
                .iter_mut()
                .find(|n| n.id == id)
                .ok_or("Unknown sheet.")?;
            if std::mem::discriminant(&n.payload) != std::mem::discriminant(&payload) {
                return Err("Sheet types cannot be changed.".into());
            }
            *n = DagNode {
                id: id.clone(),
                title,
                inputs,
                payload,
            };
            Ok(id)
        } else {
            let id = self.fresh_id(
                seq,
                if matches!(payload, Payload::Info { .. }) {
                    "i"
                } else {
                    "l"
                },
            );
            self.doc.nodes.push(DagNode {
                id: id.clone(),
                title,
                inputs,
                payload,
            });
            Ok(id)
        }
    }

    /// A graph's settings, what kind of data it draws, and its data sets in order.
    fn graph_and_sets(&self, id: &str) -> Fallible<(GraphDefinition, String, Vec<String>)> {
        let find = |id: &str| self.doc.nodes.iter().find(|n| n.id == id);
        let n = find(id).ok_or("Unknown graph.")?;
        let Payload::Graph { definition } = &n.payload else {
            return Err("Choose a graph.".into());
        };
        let def = self.graph_definitions[definition].clone();
        let source = &n
            .inputs
            .iter()
            .find(|i| i.slot == "points")
            .ok_or("Missing source.")?
            .source;
        if let Some((_, _, tab)) = self.result_tab(source) {
            let sets = def.series_styles.keys().cloned().collect();
            return Ok((def, format!("result {tab}"), sets));
        }
        let schema = &self.table(source)?.schema;
        let sets = style_keys(schema, &def);
        Ok((def, format!("{:?}", schema.kind()), sets))
    }

    pub(super) fn copy_style(&mut self, source: &str, targets: &[String]) -> Fallible<()> {
        if targets.is_empty() {
            return Err("Select at least one target graph.".into());
        }
        let (master, kind, palette) = self.graph_and_sets(source)?;
        for id in targets {
            let (mut dest, other, keys) = self.graph_and_sets(id)?;
            if id == source || other != kind {
                return Err("Choose other graphs with the same table type.".into());
            }
            for (key, src) in keys.iter().zip(palette.iter().cycle()) {
                if let Some(style) = master.series_styles.get(src) {
                    dest.series_styles.insert(key.clone(), style.clone());
                }
            }
            dest.width_pt = master.width_pt;
            dest.height_pt = master.height_pt;
            dest.font_family = master.font_family.clone();
            dest.font_size_pt = master.font_size_pt;
            dest.show_legend = master.show_legend;
            dest.show_points = master.show_points;
            dest.show_curve = master.show_curve;
            dest.error_bars = master.error_bars.clone();
            dest.plot_type = master.plot_type.clone();
            let titles = (dest.x_axis.title, dest.y_axis.title);
            dest.x_axis = master.x_axis.clone();
            dest.y_axis = master.y_axis.clone();
            (dest.x_axis.title, dest.y_axis.title) = titles;
            dest.config_version = dest.config_version.saturating_add(1);
            dest.validate()?;
            self.graph_definitions.insert(dest.id.clone(), dest);
        }
        Ok(())
    }

    pub(super) fn copy_pipeline(
        &mut self,
        source: &str,
        target: &str,
        seq: &mut u64,
    ) -> Fallible<Vec<String>> {
        let a = &self.table(source)?.schema;
        let b = &self.table(target)?.schema;
        if source == target || signature(a) != signature(b) {
            return Err("Choose a different table with matching type, variable IDs, roles and replicate layout.".into());
        }
        let title = self
            .doc
            .nodes
            .iter()
            .find(|n| n.id == target)
            .unwrap()
            .title
            .clone();
        let order = Dag::compile(&self.doc.nodes)?.affected(source);
        let mut mapping = BTreeMap::from([(source.to_string(), target.to_string())]);
        let mut created = Vec::new();
        for old in order.into_iter().skip(1) {
            let mut n = self.doc.nodes.iter().find(|n| n.id == old).unwrap().clone();
            if !matches!(
                n.payload,
                Payload::Analysis { .. } | Payload::Result { .. } | Payload::Graph { .. }
            ) {
                continue;
            }
            for input in &mut n.inputs {
                input.source = mapping
                    .get(&input.source)
                    .ok_or(
                        "This pipeline uses another source table. Copy a single-source pipeline.",
                    )?
                    .clone();
            }
            let id = self.fresh_id(seq, "copy");
            match &mut n.payload {
                Payload::Analysis { definition } => {
                    let mut def = self.definitions[definition].clone();
                    *definition = format!("adef-{id}");
                    def.id = definition.clone();
                    def.config_version = 1;
                    self.definitions.insert(def.id.clone(), def);
                }
                Payload::Graph { definition } => {
                    let mut def = self.graph_definitions[definition].clone();
                    *definition = format!("gdef-{id}");
                    def.id = definition.clone();
                    def.config_version = 1;
                    def.title = format!("{} · {title}", def.title);
                    def.validate()?;
                    let points = n.inputs.iter().find(|i| i.slot == "points");
                    if points.is_some_and(|i| i.source == target) {
                        def.validate_axes_for(&self.table(target)?.schema)?;
                    }
                    self.graph_definitions.insert(def.id.clone(), def);
                }
                _ => {}
            }
            n.id = id.clone();
            n.title = format!("{} · {title}", n.title);
            self.doc.nodes.push(n);
            mapping.insert(old, id.clone());
            created.push(id);
        }
        if created.is_empty() {
            return Err("The source table has no graphs or analyses.".into());
        }
        Ok(created)
    }

    pub(super) fn duplicate_family(
        &mut self,
        source: &str,
        clear_data: bool,
        title: Option<String>,
        seq: &mut u64,
    ) -> Fallible<(String, Vec<String>)> {
        let src_node = self
            .doc
            .nodes
            .iter()
            .find(|n| n.id == source)
            .ok_or("Unknown source data table.")?
            .clone();
        let src_table = src_node.table()?.clone();
        if src_table.derivation.is_some() {
            return Err("Choose a raw data table to duplicate its family.".into());
        }

        let new_root_id = self.fresh_id(seq, "t");
        let new_root_title = match title {
            Some(t) if !t.trim().is_empty() => name(t)?,
            _ => format!("{} (copy)", src_node.title),
        };
        let new_store = if clear_data {
            Store::default()
        } else {
            self.stores.get(source).cloned().unwrap_or_default()
        };
        let new_row_idx = if clear_data {
            RowIndex::new(src_table.row_count)
        } else {
            self.row_indices
                .get(source)
                .cloned()
                .unwrap_or_else(|| RowIndex::new(src_table.row_count))
        };

        self.doc.nodes.push(DagNode {
            id: new_root_id.clone(),
            title: new_root_title.clone(),
            inputs: vec![],
            payload: Payload::Data {
                table: DataTable {
                    storage_id: new_root_id.clone(),
                    row_count: src_table.row_count,
                    schema: src_table.schema.clone(),
                    derivation: None,
                },
            },
        });
        self.stores.insert(new_root_id.clone(), new_store);
        self.row_indices.insert(new_root_id.clone(), new_row_idx);

        let order = Dag::compile(&self.doc.nodes)?.affected(source);
        let mut mapping = BTreeMap::from([(source.to_string(), new_root_id.clone())]);
        let mut created = vec![new_root_id.clone()];

        for old in order.into_iter().skip(1) {
            let Some(mut n) = self.doc.nodes.iter().find(|n| n.id == old).cloned() else {
                continue;
            };
            // Check if all non-info inputs belong to this duplicated family
            let all_mapped = n.inputs.iter().all(|inp| {
                mapping.contains_key(&inp.source)
                    || (inp.slot == "info"
                        && self.doc.nodes.iter().any(|x| {
                            x.id == inp.source && matches!(x.payload, Payload::Info { .. })
                        }))
            });
            if !all_mapped {
                continue;
            }
            for inp in &mut n.inputs {
                if let Some(mapped) = mapping.get(&inp.source) {
                    inp.source = mapped.clone();
                }
            }
            let prefix = match &n.payload {
                Payload::Data { .. } => "t",
                Payload::Analysis { .. } => "a",
                Payload::Result { .. } => "r",
                Payload::Graph { .. } => "g",
                Payload::Layout { .. } => "l",
                Payload::Info { .. } => continue,
            };
            let id = self.fresh_id(seq, prefix);
            match &mut n.payload {
                Payload::Data { table } => {
                    table.storage_id = id.clone();
                    let st = if clear_data {
                        Store::default()
                    } else {
                        self.stores.get(&old).cloned().unwrap_or_default()
                    };
                    self.stores.insert(id.clone(), st);
                    self.row_indices
                        .insert(id.clone(), RowIndex::new(table.row_count));
                }
                Payload::Analysis { definition } => {
                    let mut def = self.definitions[definition].clone();
                    *definition = format!("adef-{id}");
                    def.id = definition.clone();
                    def.config_version = 1;
                    self.definitions.insert(def.id.clone(), def);
                }
                Payload::Graph { definition } => {
                    let mut def = self.graph_definitions[definition].clone();
                    *definition = format!("gdef-{id}");
                    def.id = definition.clone();
                    def.config_version = 1;
                    def.title = format!("{} · {new_root_title}", def.title);
                    self.graph_definitions.insert(def.id.clone(), def);
                }
                Payload::Layout { panels, .. } => {
                    for p in panels.iter_mut() {
                        if let Some(mapped_g) = mapping.get(&p.graph) {
                            p.graph = mapped_g.clone();
                        }
                    }
                }
                Payload::Result { .. } | Payload::Info { .. } => {}
            }
            n.id = id.clone();
            n.title = format!("{} · {new_root_title}", n.title);
            self.doc.nodes.push(n);
            mapping.insert(old, id.clone());
            created.push(id);
        }

        let dag = Dag::compile(&self.doc.nodes)?;
        crate::derived::recompute_derived_nodes(self, &dag, Some(&created));
        Ok((new_root_id, created))
    }
}

fn signature(schema: &TableSchema) -> Json {
    let mut value = json!(schema);
    fn strip(v: &mut Json) {
        match v {
            Json::Object(o) => {
                o.remove("title");
                o.remove("formula");
                for e in o.values_mut() {
                    strip(e)
                }
            }
            Json::Array(a) => a.iter_mut().for_each(strip),
            _ => {}
        }
    }
    strip(&mut value);
    value
}
fn style_keys(schema: &TableSchema, def: &GraphDefinition) -> Vec<String> {
    match schema {
        TableSchema::Column { columns } => columns.iter().map(|c| c.id.clone()).collect(),
        TableSchema::MultipleVariables { .. } => {
            def.variable_axes.iter().map(|a| a[1].clone()).collect()
        }
        TableSchema::Xy { y, .. }
        | TableSchema::Survival { y, .. }
        | TableSchema::Grouped { groups: y, .. }
        | TableSchema::PartsOfWhole { groups: y, .. }
        | TableSchema::Contingency { groups: y, .. }
        | TableSchema::Nested { groups: y } => y.iter().map(|s| s.id.clone()).collect(),
    }
}
