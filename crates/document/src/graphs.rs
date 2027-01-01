//! Serializable Phase 3 vector graph definitions preserving exact physical geometry (Office points)
//! for both interactive SVG/Canvas rendering and Phase 5 EMF/OLE export.
use crate::{Fallible, TableSchema};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum PlotType {
    Scatter,
    Bar,
    Box,
    Violin,
    Bubble,
    Pie,
    StackedBar,
    Donut,
    Area,
    BeforeAfter,
    HeatMap,
    /// Estimates with their intervals side by side, one row each.
    Forest,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum ErrorBarMode {
    None,
    Sd,
    Sem,
    Ci95,
    Range,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum AxisScale {
    Linear,
    Log10,
    Log2,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AxisBreak {
    pub start: f64,
    pub end: f64,
    #[serde(default = "default_gap_pt")]
    pub gap_pt: f64,
}

fn default_gap_pt() -> f64 {
    10.0
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AxisSpec {
    #[serde(default)]
    pub title: String,
    #[serde(default = "default_axis_scale")]
    pub scale: AxisScale,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub min: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max: Option<f64>,
    #[serde(default)]
    pub breaks: Vec<AxisBreak>,
    #[serde(default = "default_true")]
    pub show_grid: bool,
}

fn default_axis_scale() -> AxisScale {
    AxisScale::Linear
}
fn default_true() -> bool {
    true
}

impl Default for AxisSpec {
    fn default() -> Self {
        Self {
            title: String::new(),
            scale: AxisScale::Linear,
            min: None,
            max: None,
            breaks: Vec::new(),
            show_grid: true,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum MarkerShape {
    Circle,
    Square,
    Triangle,
    Diamond,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SeriesStyle {
    pub color: String,
    #[serde(default = "default_marker_shape")]
    pub shape: MarkerShape,
    #[serde(default = "default_size_pt")]
    pub size_pt: f64,
    #[serde(default = "default_line_width")]
    pub line_width_pt: f64,
    #[serde(default = "default_fill_opacity")]
    pub fill_opacity: f64,
    #[serde(default)]
    pub show_line: bool,
    /// Plotted against the axis on the right.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub right_axis: bool,
}

fn default_marker_shape() -> MarkerShape {
    MarkerShape::Circle
}
fn default_size_pt() -> f64 {
    4.5
}
fn default_line_width() -> f64 {
    1.75
}
fn default_fill_opacity() -> f64 {
    0.78
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ScalarHookSpec {
    pub id: String,
    pub slot: String,
    #[serde(default)]
    pub label_prefix: String,
    #[serde(default = "default_precision")]
    pub precision: u8,
    #[serde(default = "default_hook_x")]
    pub x_frac: f64,
    #[serde(default = "default_hook_y")]
    pub y_frac: f64,
}

fn default_precision() -> u8 {
    4
}
fn default_hook_x() -> f64 {
    0.72
}
fn default_hook_y() -> f64 {
    0.12
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SignificanceBracketSpec {
    pub id: String,
    pub group_a: usize,
    pub group_b: usize,
    #[serde(default)]
    pub label: String,
    #[serde(default = "default_bracket_offset")]
    pub y_offset_pt: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub result_slot: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub comparison_key: Option<String>,
    /// Data sets the bracket joins, where each row holds several side by side.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub series_a: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub series_b: Option<String>,
}

fn default_bracket_offset() -> f64 {
    18.0
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum DrawingKind {
    Text,
    Line,
    Arrow,
    Rectangle,
    Ellipse,
    Bracket,
}

/// Something drawn on top of a graph. Positions are fractions of the figure, so drawings keep
/// their place when it is resized.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Drawing {
    pub id: String,
    pub kind: DrawingKind,
    pub x1: f64,
    pub y1: f64,
    pub x2: f64,
    pub y2: f64,
    #[serde(default)]
    pub text: String,
    #[serde(default = "default_ink")]
    pub color: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fill: Option<String>,
    #[serde(default = "default_ink_width")]
    pub width_pt: f64,
    #[serde(default = "default_text_size")]
    pub size_pt: f64,
    #[serde(default)]
    pub bold: bool,
    #[serde(default)]
    pub italic: bool,
    #[serde(default)]
    pub dashed: bool,
}
fn default_ink() -> String {
    "#1e293b".into()
}
fn default_ink_width() -> f64 {
    1.25
}
fn default_text_size() -> f64 {
    12.0
}

impl Drawing {
    fn validate(&self) -> Fallible<()> {
        if self.id.trim().is_empty() {
            return Err("A drawing has no ID.".into());
        }
        if [self.x1, self.y1, self.x2, self.y2].iter().any(|v| !(-0.05..=1.05).contains(v)) {
            return Err("Keep drawings inside the figure.".into());
        }
        if !is_hex(&self.color) || self.fill.as_deref().is_some_and(|f| !is_hex(f)) {
            return Err("Choose a color for the drawing.".into());
        }
        if !(0.25..=12.0).contains(&self.width_pt) || !(5.0..=96.0).contains(&self.size_pt) {
            return Err("Line width must be 0.25 to 12 pt and text 5 to 96 pt.".into());
        }
        if self.text.chars().count() > 500 {
            return Err("Text on a graph can hold up to 500 characters.".into());
        }
        Ok(())
    }
}

/// A straight line across the plot at one value of an axis.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct Guide {
    pub id: String,
    pub axis: GuideAxis,
    pub value: f64,
    #[serde(default)]
    pub label: String,
    #[serde(default = "default_guide_ink")]
    pub color: String,
    #[serde(default = "default_true")]
    pub dashed: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum GuideAxis {
    X,
    Y,
}

fn default_guide_ink() -> String {
    "#64748b".into()
}
fn is_hex(c: &str) -> bool {
    c.len() == 7 && c.starts_with('#') && c[1..].chars().all(|d| d.is_ascii_hexdigit())
}

impl Guide {
    fn validate(&self) -> Fallible<()> {
        if self.id.trim().is_empty() || !self.value.is_finite() {
            return Err("A reference line needs a number.".into());
        }
        if !is_hex(&self.color) {
            return Err("Choose a color for the reference line.".into());
        }
        if self.label.chars().count() > 100 {
            return Err("The label of a reference line can hold up to 100 characters.".into());
        }
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct GraphDefinition {
    pub id: String,
    #[serde(default = "default_config_ver")]
    pub config_version: u64,
    pub plot_type: PlotType,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub variable_axes: Option<[String; 2]>,
    #[serde(default = "default_error_bars")]
    pub error_bars: ErrorBarMode,
    #[serde(default = "default_true")]
    pub show_points: bool,
    #[serde(default = "default_true")]
    pub show_curve: bool,
    #[serde(default = "default_width_pt")]
    pub width_pt: f64,
    #[serde(default = "default_height_pt")]
    pub height_pt: f64,
    #[serde(default)]
    pub title: String,
    #[serde(default = "default_true")]
    pub show_legend: bool,
    #[serde(default = "default_font_family")]
    pub font_family: String,
    #[serde(default = "default_font_size")]
    pub font_size_pt: f64,
    #[serde(default)]
    pub x_axis: AxisSpec,
    #[serde(default)]
    pub y_axis: AxisSpec,
    /// The axis on the right. It shows once a data set uses it.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub right_axis: Option<AxisSpec>,
    #[serde(default)]
    pub series_styles: BTreeMap<String, SeriesStyle>,
    #[serde(default)]
    pub scalar_hooks: Vec<ScalarHookSpec>,
    #[serde(default)]
    pub brackets: Vec<SignificanceBracketSpec>,
    /// Brackets linked to a result show its P value instead of stars.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub p_value_labels: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub drawings: Vec<Drawing>,
    /// Reference lines added by hand.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub guides: Vec<Guide>,
    /// Shows the reference lines that come with a graph of a result.
    #[serde(default = "default_true", skip_serializing_if = "Clone::clone")]
    pub show_guides: bool,
    /// How many points carry their name, the most extreme first.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub point_labels: u32,
    /// Which view of a result is drawn. Absent for the first one.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub result_view: Option<String>,
}
fn is_zero(n: &u32) -> bool {
    *n == 0
}

fn default_config_ver() -> u64 {
    1
}
fn default_error_bars() -> ErrorBarMode {
    ErrorBarMode::Sd
}
fn default_width_pt() -> f64 {
    540.0
}
fn default_height_pt() -> f64 {
    350.0
}
fn default_font_family() -> String {
    "Inter".into()
}
fn default_font_size() -> f64 {
    11.0
}

const DEFAULT_PALETTE: &[&str] = &[
    "#0f766e", "#2563eb", "#7c3aed", "#d97706", "#dc2626", "#059669", "#db2777", "#4f46e5",
];
const DEFAULT_SHAPES: &[MarkerShape] = &[
    MarkerShape::Circle,
    MarkerShape::Square,
    MarkerShape::Triangle,
    MarkerShape::Diamond,
];

impl GraphDefinition {
    pub fn default_for_schema(
        id: String,
        title: String,
        schema: &TableSchema,
        plot_type: Option<PlotType>,
    ) -> Self {
        let mut variable_axes = None;
        let chosen_type = plot_type.unwrap_or(match schema {
            TableSchema::MultipleVariables { .. } => PlotType::Scatter,
            TableSchema::Xy { .. } | TableSchema::Survival { .. } => PlotType::Scatter,
            TableSchema::PartsOfWhole { .. } => PlotType::Pie,
            TableSchema::Contingency { .. } => PlotType::StackedBar,
            TableSchema::Column { .. }
            | TableSchema::Grouped { .. }
            | TableSchema::Nested { .. } => PlotType::Bar,
        });
        let (x_title, y_title, series_ids): (String, String, Vec<String>) = match schema {
            TableSchema::Xy { x, y } | TableSchema::Survival { x, y } => (
                x.title.clone(),
                if matches!(schema, TableSchema::Survival { .. }) {
                    "Survival probability".into()
                } else {
                    "Response".into()
                },
                y.iter().map(|s| s.id.clone()).collect(),
            ),
            TableSchema::MultipleVariables { columns } => {
                let mut numeric = columns
                    .iter()
                    .filter(|v| v.role == crate::VariableRole::Continuous);
                match (numeric.next(), numeric.next()) {
                    (Some(x), Some(y)) => {
                        variable_axes = Some([x.id.clone(), y.id.clone()]);
                        (x.title.clone(), y.title.clone(), vec![y.id.clone()])
                    }
                    _ => (String::new(), String::new(), vec![]),
                }
            }
            TableSchema::Column { columns } => (
                "Group".into(),
                "Value".into(),
                columns.iter().map(|c| c.id.clone()).collect(),
            ),
            TableSchema::Nested { groups } => (
                "Group".into(),
                "Value".into(),
                groups.iter().map(|g| g.id.clone()).collect(),
            ),
            TableSchema::Grouped { row_factor, groups }
            | TableSchema::Contingency { row_factor, groups }
            | TableSchema::PartsOfWhole { row_factor, groups } => (
                row_factor.title.clone(),
                if matches!(schema, TableSchema::Contingency { .. }) {
                    "Count".into()
                } else {
                    "Value".into()
                },
                groups.iter().map(|g| g.id.clone()).collect(),
            ),
        };
        let mut styles = BTreeMap::new();
        for (i, sid) in series_ids.into_iter().enumerate() {
            styles.insert(
                sid,
                SeriesStyle {
                    color: DEFAULT_PALETTE[i % DEFAULT_PALETTE.len()].to_owned(),
                    shape: DEFAULT_SHAPES[i % DEFAULT_SHAPES.len()],
                    size_pt: 4.5,
                    line_width_pt: 1.75,
                    fill_opacity: 0.78,
                    right_axis: false,
                    show_line: matches!(chosen_type, PlotType::Scatter)
                        && matches!(
                            schema,
                            TableSchema::Xy { .. } | TableSchema::Survival { .. }
                        ),
                },
            );
        }
        Self {
            id,
            config_version: 1,
            plot_type: chosen_type,
            variable_axes,
            error_bars: if matches!(
                schema,
                TableSchema::Contingency { .. }
                    | TableSchema::MultipleVariables { .. }
                    | TableSchema::Survival { .. }
                    | TableSchema::PartsOfWhole { .. }
            ) {
                ErrorBarMode::None
            } else {
                ErrorBarMode::Sd
            },
            show_points: true,
            show_curve: true,
            width_pt: default_width_pt(),
            height_pt: default_height_pt(),
            title,
            show_legend: true,
            font_family: default_font_family(),
            font_size_pt: default_font_size(),
            x_axis: AxisSpec {
                title: x_title,
                scale: AxisScale::Linear,
                min: None,
                max: None,
                breaks: vec![],
                show_grid: matches!(
                    schema,
                    TableSchema::Xy { .. } | TableSchema::Survival { .. }
                ),
            },
            right_axis: None,
            y_axis: AxisSpec {
                title: y_title,
                scale: AxisScale::Linear,
                min: None,
                max: None,
                breaks: vec![],
                show_grid: true,
            },
            series_styles: styles,
            scalar_hooks: vec![],
            brackets: vec![],
            p_value_labels: false,
            drawings: vec![],
            guides: vec![],
            show_guides: true,
            point_labels: 0,
            result_view: None,
        }
    }

    pub fn validate_axes_for(&self, schema: &TableSchema) -> Fallible<()> {
        match (schema, &self.variable_axes) {
            (TableSchema::MultipleVariables { columns }, Some(ids))
                if self.plot_type == PlotType::Scatter
                    && ids[0] != ids[1]
                    && ids.iter().all(|id| {
                        columns
                            .iter()
                            .any(|v| &v.id == id && v.role == crate::VariableRole::Continuous)
                    }) =>
            {
                Ok(())
            }
            (TableSchema::MultipleVariables { .. }, _) => {
                Err("Choose two distinct continuous variables for a scatter plot.".into())
            }
            (_, Some(_)) => Err("Variable axes require a Multiple Variables table.".into()),
            _ => Ok(()),
        }
    }

    pub fn validate(&self) -> Fallible<()> {
        if self.id.trim().is_empty() {
            return Err("Graph definition ID cannot be empty.".into());
        }
        if !self.width_pt.is_finite()
            || !self.height_pt.is_finite()
            || !(160.0..=2400.0).contains(&self.width_pt)
            || !(120.0..=2400.0).contains(&self.height_pt)
        {
            return Err("Graph physical dimensions must be between 160×120 pt and 2400×2400 pt.".into());
        }
        if !self.font_size_pt.is_finite() || !(6.0..=36.0).contains(&self.font_size_pt) {
            return Err("Graph font size must be between 6 pt and 36 pt.".into());
        }
        validate_axis(&self.x_axis, "X")?;
        validate_axis(&self.y_axis, "Y")?;
        if let Some(axis) = &self.right_axis {
            validate_axis(axis, "Right Y")?;
        }
        for hook in &self.scalar_hooks {
            if hook.id.trim().is_empty() || hook.slot.trim().is_empty() {
                return Err("Scalar hook ID and input slot must be non-empty.".into());
            }
            if !hook.x_frac.is_finite()
                || !hook.y_frac.is_finite()
                || !(0.0..=1.0).contains(&hook.x_frac)
                || !(0.0..=1.0).contains(&hook.y_frac)
            {
                return Err("Scalar hook coordinates must lie within [0, 1].".into());
            }
        }
        for br in &self.brackets {
            // Two bars of one row count as distinct: they belong to different data sets.
            if br.id.trim().is_empty() || (br.group_a == br.group_b && br.series_a == br.series_b) {
                return Err("Significance brackets must connect two distinct groups.".into());
            }
            if !br.y_offset_pt.is_finite() || !(4.0..=400.0).contains(&br.y_offset_pt) {
                return Err("Bracket vertical offset must be between 4 pt and 400 pt.".into());
            }
        }
        if self.drawings.len() > 200 {
            return Err("A graph holds up to 200 drawings.".into());
        }
        if self.guides.len() > 50 {
            return Err("A graph holds up to 50 reference lines.".into());
        }
        if self.point_labels > 200 {
            return Err("Name up to 200 points.".into());
        }
        self.guides.iter().try_for_each(Guide::validate)?;
        self.drawings.iter().try_for_each(Drawing::validate)
    }
}

fn validate_axis(axis: &AxisSpec, name: &str) -> Fallible<()> {
    if let Some(lo) = axis.min {
        if !lo.is_finite() {
            return Err(format!("{name} axis minimum must be finite."));
        }
        if axis.scale != AxisScale::Linear && lo <= 0.0 {
            return Err(format!("{name} logarithmic axis minimum must be > 0."));
        }
    }
    if let Some(hi) = axis.max {
        if !hi.is_finite() {
            return Err(format!("{name} axis maximum must be finite."));
        }
        if axis.scale != AxisScale::Linear && hi <= 0.0 {
            return Err(format!("{name} logarithmic axis maximum must be > 0."));
        }
    }
    if let (Some(lo), Some(hi)) = (axis.min, axis.max) {
        if lo >= hi {
            return Err(format!("{name} axis minimum must be less than maximum."));
        }
    }
    let mut sorted = axis.breaks.clone();
    sorted.sort_by(|a, b| a.start.total_cmp(&b.start));
    for b in &sorted {
        if !b.start.is_finite()
            || !b.end.is_finite()
            || !b.gap_pt.is_finite()
            || b.start >= b.end
            || !(4.0..=60.0).contains(&b.gap_pt)
        {
            return Err(format!("Invalid {name} axis break range or gap."));
        }
        if axis.scale != AxisScale::Linear && (b.start <= 0.0 || b.end <= 0.0) {
            return Err(format!("{name} logarithmic axis breaks must be strictly positive."));
        }
    }
    for pair in sorted.windows(2) {
        if pair[0].end >= pair[1].start {
            return Err(format!("{name} axis breaks must not overlap."));
        }
    }
    Ok(())
}
