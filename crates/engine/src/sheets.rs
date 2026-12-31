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

    fn graph_and_schema(&self, id: &str) -> Fallible<(GraphDefinition, &TableSchema)> {
        let n = self
            .doc
            .nodes
            .iter()
            .find(|n| n.id == id)
            .ok_or("Unknown graph.")?;
        let Payload::Graph { definition } = &n.payload else {
            return Err("Choose a graph.".into());
        };
        let source = &n
            .inputs
            .iter()
            .find(|i| i.slot == "points")
            .ok_or("Missing source.")?
            .source;
        Ok((
            self.graph_definitions[definition].clone(),
            &self.table(source)?.schema,
        ))
    }

    pub(super) fn copy_style(&mut self, source: &str, targets: &[String]) -> Fallible<()> {
        if targets.is_empty() {
            return Err("Select at least one target graph.".into());
        }
        let (master, schema) = self.graph_and_schema(source)?;
        let kind = schema.kind();
        let palette = style_keys(schema, &master);
        for id in targets {
            let (mut dest, schema) = self.graph_and_schema(id)?;
            if id == source || schema.kind() != kind {
                return Err("Choose other graphs with the same table type.".into());
            }
            let keys = style_keys(schema, &dest);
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
            dest.validate_axes_for(schema)?;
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
                    def.validate_axes_for(&self.table(target)?.schema)?;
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
