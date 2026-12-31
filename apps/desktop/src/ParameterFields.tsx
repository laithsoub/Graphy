type Values = Record<string, unknown>;
const choices: Record<string, Record<string, string>> = {
  correction: {
    bh: "Benjamini–Hochberg (FDR)",
    by: "Benjamini–Yekutieli (FDR)",
    holm: "Holm",
    bonferroni: "Bonferroni",
  },
  linkage: {
    ward: "Ward",
    average: "Average",
    single: "Single",
    complete: "Complete",
  },
  screenMethod: {
    welch: "Welch t test",
    paired: "Paired t test",
    mannWhitney: "Mann–Whitney",
    wilcoxon: "Wilcoxon signed rank",
  },
  postHoc: {
    gamesHowell: "Games–Howell",
    tamhane: "Tamhane T2",
    dunnettT3: "Dunnett T3",
    dunn: "Dunn with Holm adjustment",
  },
  design: {
    independent: "Independent, equal group sizes",
    paired: "Paired differences",
  },
};
const fields: Record<string, [string, number?, number?, number?]> = {
  bins: ["Number of bins", 1, 500],
  seed: ["Random seed", 0, 2147483647],
  window: ["Window (odd number of points)", 1, 101, 2],
  clusters: ["Clusters", 2, 50],
  starts: ["Random starts", 1, 50],
  alpha: ["Significance threshold", 0.0001, 0.9999, 0],
  n: ["N per group or pairs", 2, 1000000],
  power: ["Target power", 0.0001, 0.99999, 0],
  effect: ["Standardized effect", 0.000001, 20, 0],
  nA: ["Group A size", 1, 1000000],
  nB: ["Group B size", 1, 1000000],
  probA: ["Event probability A", 0, 1, 0],
  probB: ["Event probability B", 0, 1, 0],
  correction: ["Multiplicity correction"],
  linkage: ["Linkage"],
  screenMethod: ["Two-sided test"],
  postHoc: ["Comparison method"],
  design: ["Study design"],
};
const supported = new Set([
  "column.frequency",
  "column.stack",
  "column.power",
  "column.monte_carlo",
  "column.pairwise",
  "xy.calculus",
  "variables.parallel",
  "variables.hierarchical",
  "variables.kmeans",
  "grouped.screen",
  "contingency.simulate",
]);
export function ParameterFields({
  operation,
  values,
  defaults,
  change,
}: {
  operation: string;
  values: Values;
  defaults: Values;
  change: (v: Values) => void;
}) {
  if (!supported.has(operation)) return null;
  const batch = operation === "column.monte_carlo";
  const settings: typeof fields = {
    ...fields,
    iterations: batch
      ? ["Simulation runs", 100, 100000]
      : ["Permutations", 20, 1000],
  };
  if (batch) settings.effect = ["Standardized effect", -20, 20, 0];
  if (batch || operation === "column.power")
    settings.alpha = ["Significance level", 0.0001, 0.2, 0];
  return (
    <div className="parameterGrid">
      {Object.keys(defaults).map((key) => {
        const [label, min, max, step = 1] = settings[key];
        const value = String(values[key] ?? defaults[key]);
        const set = (v: unknown) => change({ ...values, [key]: v });
        return (
          <label key={key}>
            {label}
            {choices[key] ? (
              <select value={value} onChange={(e) => set(e.target.value)}>
                {Object.entries(choices[key]).map(([id, title]) => (
                  <option value={id} key={id}>
                    {title}
                  </option>
                ))}
              </select>
            ) : (
              <input
                required
                type="number"
                min={min}
                max={max}
                step={step || "any"}
                value={value}
                onChange={(e) =>
                  set(e.target.value === "" ? "" : e.target.valueAsNumber)
                }
              />
            )}
          </label>
        );
      })}
    </div>
  );
}
