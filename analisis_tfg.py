"""Analysis of the evaluation of the agent on both datasets.

Compares two methods of schema retrieval (INFO.VIEW vs. Fabric API) on the
Transfermarkt and S&P 500 semantic models, and compares both datasets.

Input: a CSV with one row per run and the columns dataset, via, pregunta_id,
repeticion, segundos_total, segundos_herramientas, segundos_describe,
n_llamadas, ruta, tokens_totales, error and correcta.

Tests:
- Accuracy between methods or datasets: McNemar's exact test at question
  level. A question counts as correct for a method when at least 2 of its 3
  runs are correct (at least 4 of 6 when comparing datasets). The test uses
  only the discordant questions (correct with one and incorrect with the other).
- Accuracy by question features (questions 3 to 15, both datasets together):
  Fisher's exact test at question level. A question counts as correct when at
  least 4 of its 6 runs are correct. Each feature splits the 26 questions
  (13 per dataset) into two independent groups.
- Time, tool calls and tokens between methods: Wilcoxon signed-rank test,
  paired by question, using the median of the three repetitions.
- Time per describe_table_schema call between datasets: Mann-Whitney U test
  (different semantic models, so the samples are independent).

Failed runs count as incorrect answers and are excluded from time and tokens.

Usage:
    python analisis_tfg.py
    python analisis_tfg.py results_all.csv output_folder
"""

import sys
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from scipy.stats import wilcoxon, mannwhitneyu, binomtest, fisher_exact

# Default paths are relative to this file, so the script also runs with no arguments
HERE = Path(__file__).resolve().parent
CSV = sys.argv[1] if len(sys.argv) > 1 else HERE / "resultados" / "resultados_todos_corregidos.csv"
OUT = sys.argv[2] if len(sys.argv) > 2 else HERE / "resultados"

df = pd.read_csv(CSV)
df["method"] = df["via"].map({"infoview": "INFO.VIEW", "api": "Fabric API"})
df["data"] = df["dataset"].map({"transfermarkt": "Transfermarkt", "sp500": "S&P 500"})
METHODS = ["INFO.VIEW", "Fabric API"]
DATASETS = ["Transfermarkt", "S&P 500"]
COLORS = {"INFO.VIEW": "#2a78d6", "Fabric API": "#eb6834"}

# Question N follows the same template in both datasets
TYPES = {
    1: "Discovery", 2: "Discovery", 14: "Discovery", 16: "Discovery",
    3: "Simple value", 4: "Simple value",
    5: "Filtered value", 6: "Filtered value", 12: "Filtered value",
    7: "Comparison", 8: "Comparison",
    9: "Ranking", 10: "Ranking",
    11: "Evolution over time",
    13: "Cross-table",
    15: "Similar measures", 17: "Ambiguous",
    18: "Out of scope", 19: "Out of scope",
}
TYPE_ORDER = ["Discovery", "Simple value", "Filtered value", "Comparison", "Ranking",
              "Evolution over time", "Cross-table", "Similar measures", "Ambiguous", "Out of scope"]
df["type"] = df["pregunta_id"].map(TYPES)

df["n_desc"] = df["ruta"].fillna("").str.count("describe_table_schema")
ok = df[df.error.isna()].copy()
desc = ok[ok.n_desc > 0].copy()
desc["describe_per_call"] = desc.segundos_describe / desc.n_desc

serif = [f for f in ["Times New Roman", "Liberation Serif", "DejaVu Serif"]
         if any(f == x.name for x in font_manager.fontManager.ttflist)]
plt.rcParams.update({
    "font.family": "serif", "font.serif": serif, "font.size": 10,
    "axes.edgecolor": "#c3c2b7", "axes.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False,
    "xtick.color": "#444444", "ytick.color": "#444444",
    "axes.labelcolor": "#222222", "savefig.dpi": 300,
})

lines = []
out = lines.append


def iqr(series, fmt="{:.2f}"):
    q1, med, q3 = np.percentile(series.dropna(), [25, 50, 75])
    return f"{fmt.format(med)} [{fmt.format(q1)}, {fmt.format(q3)}]"


def mcnemar(a, b):
    """Exact McNemar test for two paired boolean Series indexed by question.

    Returns (b10, b01, p): questions correct only with a, only with b, p-value.
    Under H0 the discordant questions split 50/50, so b10 ~ Binomial(b10 + b01, 0.5).
    """
    b10 = int((a & ~b).sum())
    b01 = int((~a & b).sum())
    p = binomtest(b10, b10 + b01, 0.5).pvalue if b10 + b01 > 0 else 1.0
    return b10, b01, p


def correct_questions(sub, by, threshold):
    """Number of correct runs per question and group, and whether it reaches the threshold."""
    runs = sub.groupby(["pregunta_id", by]).correcta.sum().unstack()
    return runs, runs >= threshold


# ---------------- Accuracy by dataset and method ----------------
out("ACCURACY BY DATASET AND METHOD")
for ds in DATASETS:
    sub = df[df.data == ds]
    for m in METHODS:
        s = sub[sub.method == m]
        n_ok, n, n_fail = int(s.correcta.sum()), len(s), int(s.error.notna().sum())
        out(f"{ds} | {m}: {n_ok}/{n} = {n_ok / n * 100:.1f}% | failed runs {n_fail}")
    core = sub[~sub.pregunta_id.isin([2, 17, 18, 19])]
    out(f"{ds}: excluding questions 2, 17, 18, 19: " +
        ", ".join(f"{m} {core[core.method == m].correcta.sum()}/{len(core[core.method == m])}" for m in METHODS))
tot = {ds: (int(df[df.data == ds].correcta.sum()), len(df[df.data == ds])) for ds in DATASETS}
out("Both methods together: " + ", ".join(f"{ds} {v[0]}/{v[1]} = {v[0] / v[1] * 100:.1f}%" for ds, v in tot.items()))

# ---------------- McNemar at question level ----------------
out("\nACCURACY AT QUESTION LEVEL (McNemar's exact test)")
out("A question is correct for a method when at least 2 of its 3 runs are correct.")
for ds in DATASETS:
    runs, corr = correct_questions(df[df.data == ds], "method", 2)
    a, b = corr[METHODS[0]], corr[METHODS[1]]
    b10, b01, p = mcnemar(a, b)
    out(f"\n{ds}: correct questions {METHODS[0]} {int(a.sum())}/19, {METHODS[1]} {int(b.sum())}/19")
    out(f"  correct only with {METHODS[0]}: {b10} {list(corr.index[a & ~b])}")
    out(f"  correct only with {METHODS[1]}: {b01} {list(corr.index[~a & b])}")
    out(f"  McNemar exact p = {p:.3f}")
    out("  Correct runs per question (out of 3):")
    out("  " + runs[METHODS].astype(int).to_string().replace("\n", "\n  "))

out("\nBetween datasets: a question is correct when at least 4 of its 6 runs are correct.")
runs, corr = correct_questions(df, "data", 4)
a, b = corr[DATASETS[0]], corr[DATASETS[1]]
b10, b01, p = mcnemar(a, b)
out(f"Correct questions {DATASETS[0]} {int(a.sum())}/19, {DATASETS[1]} {int(b.sum())}/19")
out(f"  correct only in {DATASETS[0]}: {b10} {list(corr.index[a & ~b])}")
out(f"  correct only in {DATASETS[1]}: {b01} {list(corr.index[~a & b])}")
out(f"  McNemar exact p = {p:.3f}")
out("  Correct runs per question (out of 6):")
out("  " + runs[DATASETS].astype(int).to_string().replace("\n", "\n  "))

# ---------------- Accuracy by type ----------------
out("\nACCURACY BY TYPE (correct/runs)")
acc_type = (df.groupby(["type", "data", "method"]).correcta.agg(["sum", "count"]))
qn = df.groupby("type").pregunta_id.unique()
for t in TYPE_ORDER:
    cells = []
    for ds in DATASETS:
        for m in METHODS:
            s, c = acc_type.loc[(t, ds, m)]
            cells.append(f"{ds} {m} {s}/{c} ({s / c * 100:.0f}%)")
    out(f"{t} (questions {', '.join(map(str, sorted(qn[t])))}): " + " | ".join(cells))

# ---------------- Accuracy by question features (Fisher) ----------------
# Features of the data questions (Table 9 of the report):
# (number of tables used by the reference query, temporal, predefined measure gives the answer)
FEATURES = {
    "Transfermarkt": {
        3: (1, False, True), 4: (1, False, False), 5: (2, False, True),
        6: (2, False, True), 7: (1, False, False), 8: (1, True, True),
        9: (2, False, True), 10: (1, False, True), 11: (2, True, True),
        12: (3, True, True), 13: (2, False, False), 14: (1, False, False),
        15: (1, False, False),
    },
    "S&P 500": {
        3: (1, False, True), 4: (1, False, True), 5: (1, False, True),
        6: (2, False, True), 7: (1, False, True), 8: (2, True, True),
        9: (1, False, True), 10: (1, False, True), 11: (2, True, True),
        12: (2, True, True), 13: (2, False, True), 14: (1, False, False),
        15: (1, True, False),
    },
}

out("\nACCURACY BY QUESTION FEATURES (questions 3 to 15, Fisher's exact test)")
out("A question is correct when at least 4 of its 6 runs are correct.")
rows = []
for ds, feats in FEATURES.items():
    runs = df[df.data == ds].groupby("pregunta_id").correcta.sum()
    for q, (n_tables, temporal, measure) in feats.items():
        rows.append({"dataset": ds, "question": q, "correct_runs": int(runs[q]),
                     "correct": runs[q] >= 4, "multi_table": n_tables > 1,
                     "temporal": temporal, "measure": measure})
feat = pd.DataFrame(rows)
for col, name, labels in [
    ("multi_table", "Tables used", {False: "One table", True: "Two or more"}),
    ("temporal", "Temporal", {False: "No", True: "Yes"}),
    ("measure", "Predefined measure", {False: "No", True: "Yes"}),
]:
    g = feat.groupby(col).correct.agg(["sum", "count"])
    table = [[g.loc[v, "sum"], g.loc[v, "count"] - g.loc[v, "sum"]] for v in (False, True)]
    p = fisher_exact(table).pvalue
    out(f"{name}: " + ", ".join(f"{labels[v]} {g.loc[v, 'sum']}/{g.loc[v, 'count']}" for v in (False, True))
        + f" | Fisher p = {p:.2f}")
out("Questions answered incorrectly (correct runs out of 6):")
out("  " + feat[~feat.correct][["dataset", "question", "correct_runs"]].to_string(index=False).replace("\n", "\n  "))

# ---------------- Time and tokens by method (paired Wilcoxon) ----------------
out("\nTIME, CALLS AND TOKENS BY METHOD: median [IQR], Fabric API higher in k of n questions, Wilcoxon p")
metrics = [
    ("Total time per question (s)", ok, "segundos_total", "{:.2f}"),
    ("Tool time per question (s)", ok, "segundos_herramientas", "{:.2f}"),
    ("Time per describe_table_schema call (s)", desc, "describe_per_call", "{:.2f}"),
    ("Tool calls per question", ok, "n_llamadas", "{:.1f}"),
    ("Total tokens per question", ok, "tokens_totales", "{:,.0f}"),
]
for ds in DATASETS:
    out(f"-- {ds}")
    for name, data, col, fmt in metrics:
        sub = data[data.data == ds]
        a = sub[sub.method == "INFO.VIEW"][col]
        b = sub[sub.method == "Fabric API"][col]
        paired = sub.groupby(["pregunta_id", "method"])[col].median().unstack().dropna()
        p = wilcoxon(paired["Fabric API"], paired["INFO.VIEW"]).pvalue
        k = int((paired["Fabric API"] > paired["INFO.VIEW"]).sum())
        out(f"{name}: INFO.VIEW {iqr(a, fmt)} | Fabric API {iqr(b, fmt)} | {k} of {len(paired)} | p = {p:.2g}")
    sub = desc[desc.data == ds]
    out(f"describe per call ranges: " + ", ".join(
        f"{m} min {sub[sub.method == m].describe_per_call.min():.2f} max {sub[sub.method == m].describe_per_call.max():.2f}"
        for m in METHODS))

out("\nDESCRIBE PER CALL BETWEEN DATASETS (Mann-Whitney)")
for m in METHODS:
    a = desc[(desc.method == m) & (desc.data == "Transfermarkt")].describe_per_call
    b = desc[(desc.method == m) & (desc.data == "S&P 500")].describe_per_call
    out(f"{m}: Transfermarkt {np.median(a):.2f} s vs S&P 500 {np.median(b):.2f} s, p = {mannwhitneyu(a, b).pvalue:.2g}")

open(f"{OUT}/summary_all.txt", "w").write("\n".join(lines))
print("\n".join(lines))


# ---------------- Figures ----------------
def boxes(ax, groups, labels, colors, fmt="{:.2f} s", top=None):
    """Box plot; values above `top` are drawn as a marker on the upper edge with their value."""
    bp = ax.boxplot(groups, tick_labels=labels, widths=0.55, patch_artist=True,
                    medianprops=dict(color="#222222", linewidth=1.4),
                    flierprops=dict(marker="o", markersize=3.5, markerfacecolor="white",
                                    markeredgecolor="#666666"),
                    whiskerprops=dict(color="#666666"), capprops=dict(color="#666666"))
    for patch, c in zip(bp["boxes"], colors):
        patch.set_facecolor(c); patch.set_alpha(0.85); patch.set_edgecolor("#444444")
    for i, v in enumerate(groups, start=1):
        ax.text(i + 0.32, np.median(v), fmt.format(np.median(v)), va="center", fontsize=7.5, color="#222222")
    ax.yaxis.grid(True, color="#e1e0d9", linewidth=0.6)
    ax.set_axisbelow(True)
    if top is not None:
        ax.set_ylim(0, top)
        for i, v in enumerate(groups, start=1):
            for val in v[v > top]:
                ax.plot(i, top * 0.97, marker="^", color="#666666", markersize=5, clip_on=False)
                ax.text(i + 0.1, top * 0.94, f"{val:.0f} s", fontsize=7, color="#444444", va="top")


# Figure A: accuracy by type, one panel per dataset
fig, axes = plt.subplots(1, 2, figsize=(6.5, 4.0), sharey=True)
y = np.arange(len(TYPE_ORDER))
h = 0.36
for ax, ds in zip(axes, DATASETS):
    for i, m in enumerate(METHODS):
        vals = [acc_type.loc[(t, ds, m), "sum"] / acc_type.loc[(t, ds, m), "count"] * 100 for t in TYPE_ORDER]
        pos = y + (i - 0.5) * (h + 0.04)
        ax.barh(pos, vals, height=h, color=COLORS[m], label=m, edgecolor="white", linewidth=0.8)
        for yy, v in zip(pos, vals):
            ax.text(v + 1.5, yy, f"{v:.0f}%", va="center", fontsize=7, color="#444444")
    ax.set_title(ds, fontsize=10)
    ax.set_xlim(0, 118)
    ax.set_xticks([0, 50, 100], ["0%", "50%", "100%"])
    ax.xaxis.grid(True, color="#e1e0d9", linewidth=0.6)
    ax.set_axisbelow(True)
axes[0].set_yticks(y, [f"{t} ({len(qn[t])})" for t in TYPE_ORDER])
axes[0].invert_yaxis()
fig.supxlabel("Correct answers", fontsize=10)
handles, labels = axes[0].get_legend_handles_labels()
fig.legend(handles, labels, loc="upper center", ncol=2, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0, 1, 0.94))
fig.savefig(f"{OUT}/Figure6_accuracy_by_type.png")
plt.close(fig)

# Figure B: accuracy and total time by dataset and method
fig, axes = plt.subplots(1, 2, figsize=(6.5, 3.2))
x = np.arange(len(DATASETS))
w = 0.36
for i, m in enumerate(METHODS):
    vals = [df[(df.data == ds) & (df.method == m)].correcta.mean() * 100 for ds in DATASETS]
    pos = x + (i - 0.5) * (w + 0.04)
    axes[0].bar(pos, vals, width=w, color=COLORS[m], label=m, edgecolor="white", linewidth=0.8)
    for xx, v in zip(pos, vals):
        axes[0].text(xx, v + 1.5, f"{v:.1f}%", ha="center", fontsize=7.5, color="#444444")
axes[0].set_xticks(x, DATASETS)
axes[0].set_ylim(0, 105)
axes[0].set_yticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
axes[0].set_ylabel("Correct answers")
axes[0].set_title("(a) Accuracy", fontsize=10)
axes[0].yaxis.grid(True, color="#e1e0d9", linewidth=0.6)
axes[0].set_axisbelow(True)
groups, labels, colors = [], [], []
for ds in DATASETS:
    for m in METHODS:
        groups.append(ok[(ok.data == ds) & (ok.method == m)].segundos_total)
        labels.append(f"{'TM' if ds == 'Transfermarkt' else 'S&P'}\n{m}")
        colors.append(COLORS[m])
boxes(axes[1], groups, labels, colors, fmt="{:.1f}", top=60)
axes[1].set_ylabel("Total time per question (s)")
axes[1].set_title("(b) Response time", fontsize=10)
axes[1].tick_params(axis="x", labelsize=7.5)
handles, lab = axes[0].get_legend_handles_labels()
fig.legend(handles, lab, loc="upper center", ncol=2, frameon=False, fontsize=9)
fig.tight_layout(rect=(0, 0, 1, 0.92))
fig.savefig(f"{OUT}/Figure7_datasets_comparison.png")
plt.close(fig)

# Figure C: time distributions, rows = dataset, columns = total / describe
fig, axes = plt.subplots(2, 2, figsize=(6.5, 5.6))
for r, ds in enumerate(DATASETS):
    for c, (data, col, ylabel, title) in enumerate([
        (ok, "segundos_total", "Total time (s)", "Complete answer"),
        (desc, "describe_per_call", "Time per call (s)", "describe_table_schema"),
    ]):
        ax = axes[r, c]
        sub = data[data.data == ds]
        boxes(ax, [sub[sub.method == m][col] for m in METHODS], METHODS, [COLORS[m] for m in METHODS],
              top=60 if c == 0 else 20)
        ax.set_ylabel(ylabel)
        ax.set_title(f"({'ab'[c] if r == 0 else 'cd'[c]}) {ds}, {title.lower() if c == 0 else title}", fontsize=9.5)
fig.tight_layout()
fig.savefig(f"{OUT}/Figure8_time_by_method.png")
plt.close(fig)

# Figure D: tokens, one panel per dataset, log scale
fig, axes = plt.subplots(1, 2, figsize=(6.5, 3.2), sharey=True)
for ax, ds in zip(axes, DATASETS):
    sub = ok[ok.data == ds]
    boxes(ax, [sub[sub.method == m].tokens_totales.dropna() for m in METHODS], METHODS,
          [COLORS[m] for m in METHODS], fmt="{:,.0f}")
    ax.set_yscale("log")
    ax.set_yticks([1000, 3000, 10000, 30000, 100000, 300000],
                  ["1,000", "3,000", "10,000", "30,000", "100,000", "300,000"])
    ax.minorticks_off()
    ax.set_title(ds, fontsize=10)
axes[0].set_ylabel("Total tokens per question (log scale)")
fig.tight_layout()
fig.savefig(f"{OUT}/Figure9_tokens_by_method.png")
plt.close(fig)