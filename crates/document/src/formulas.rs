//! Formulas reference variables by ID. Compile them before accepting a table edit or file.
use super::*;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
#[serde(tag = "kind", rename_all = "camelCase", deny_unknown_fields)]
pub enum Formula {
    Ratio {
        source: String,
        other: String,
    },
    Sum {
        source: String,
        other: String,
    },
    Difference {
        source: String,
        other: String,
    },
    Product {
        source: String,
        other: String,
    },
    Log10 {
        source: String,
    },
    Ln {
        source: String,
    },
    Normalize {
        source: String,
    },
    Standardize {
        source: String,
    },
    Threshold {
        source: String,
        cutoff: f64,
        below: f64,
        otherwise: f64,
    },
}

impl Formula {
    fn inputs(&self) -> Fallible<(&str, Option<&str>)> {
        use Formula::*;
        Ok(match self {
            Ratio { source, other }
            | Sum { source, other }
            | Difference { source, other }
            | Product { source, other } => (source, Some(other)),
            Log10 { source } | Ln { source } | Normalize { source } | Standardize { source } => {
                (source, None)
            }
            Threshold {
                source,
                cutoff,
                below,
                otherwise,
            } => {
                if ![cutoff, below, otherwise].iter().all(|n| n.is_finite()) {
                    return Err("Enter finite threshold values.".into());
                }
                (source, None)
            }
        })
    }
}

pub struct FormulaStep<'a> {
    pub output: usize,
    pub source: usize,
    pub other: Option<usize>,
    pub formula: &'a Formula,
}

impl TableSchema {
    pub fn calculated(&self, index: usize) -> bool {
        matches!(self, Self::MultipleVariables {columns} if columns.get(index).is_some_and(|v| v.formula.is_some()))
    }

    pub fn has_formulas(&self) -> bool {
        matches!(self, Self::MultipleVariables {columns} if columns.iter().any(|v| v.formula.is_some()))
    }

    pub fn formula_plan(&self) -> Fallible<Vec<FormulaStep<'_>>> {
        let Self::MultipleVariables { columns } = self else {
            return Ok(vec![]);
        };
        if !self.has_formulas() {
            return Ok(vec![]);
        }
        let numeric: BTreeMap<_, _> = columns
            .iter()
            .enumerate()
            .filter(|(_, v)| v.role == VariableRole::Continuous)
            .map(|(i, v)| (v.id.as_str(), i))
            .collect();
        let resolve = |id: &str| {
            numeric
                .get(id)
                .copied()
                .ok_or("Select an existing continuous variable.")
        };
        let mut pending = vec![0; columns.len()];
        let mut users = vec![vec![]; columns.len()];
        let mut ready = VecDeque::new();
        let mut steps = BTreeMap::new();
        for (output, v) in columns.iter().enumerate() {
            let Some(formula) = &v.formula else { continue };
            if v.role != VariableRole::Continuous {
                return Err("Calculated variables must be continuous.".into());
            }
            let (a, b) = formula.inputs()?;
            let source = resolve(a)?;
            let other = b.map(resolve).transpose()?;
            for input in [Some(source), other].into_iter().flatten() {
                if self.calculated(input) {
                    pending[output] += 1;
                    users[input].push(output);
                }
            }
            if pending[output] == 0 {
                ready.push_back(output)
            }
            steps.insert(
                output,
                FormulaStep {
                    output,
                    source,
                    other,
                    formula,
                },
            );
        }
        let mut plan = Vec::new();
        while let Some(i) = ready.pop_front() {
            plan.push(steps.remove(&i).unwrap());
            for &user in &users[i] {
                pending[user] -= 1;
                if pending[user] == 0 {
                    ready.push_back(user)
                }
            }
        }
        if !steps.is_empty() {
            return Err("Circular reference. A formula cannot depend on itself, even through another column.".into());
        }
        Ok(plan)
    }
}
