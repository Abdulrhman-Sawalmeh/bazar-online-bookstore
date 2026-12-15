"""Render benchmark results as Markdown tables and standalone SVG plots."""

import argparse
import csv
from html import escape
import json
from pathlib import Path

MODES = ("cache_enabled", "cache_disabled", "unfenced_control")
LABELS = {"cache_enabled": "Cache enabled", "cache_disabled": "Cache disabled",
          "unfenced_control": "Unfenced control"}
COLORS = ("#2563eb", "#64748b", "#b45309")
OPS = {"lookup": "Warm lookup", "search": "Topic search", "purchase": "Purchase",
       "catalog_update": "Catalog update", "post_purchase_lookup": "First lookup after purchase",
       "post_update_lookup": "First lookup after update"}


def plot(path, title, ops, rows):
    width, left, right = 900, 235, 75
    group_height = 92
    height = 100 + group_height * len(ops)
    limit = max(float(rows[m, op]["mean_ms"]) for m in MODES for op in ops) * 1.12 or 1
    scale = (width-left-right)/limit
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="24" y="30" font-family="sans-serif" font-size="20" font-weight="bold" fill="#0f172a">{escape(title)}</text>',
             '<text x="24" y="49" font-family="sans-serif" font-size="12" fill="#475569">Mean response time (ms); shorter is faster</text>']
    for i, mode in enumerate(MODES):
        x = 24 + i*245
        parts.extend([f'<rect x="{x}" y="65" width="12" height="12" fill="{COLORS[i]}"/>',
                      f'<text x="{x+18}" y="76" font-family="sans-serif" font-size="12" fill="#334155">{LABELS[mode]}</text>'])
    for j, op in enumerate(ops):
        y = 96 + j*group_height
        parts.append(f'<text x="24" y="{y+37}" font-family="sans-serif" font-size="13" fill="#0f172a">{escape(OPS[op])}</text>')
        for i, mode in enumerate(MODES):
            mean = float(rows[mode, op]["mean_ms"])
            yy = y+i*22
            bar = mean*scale
            parts.append(f'<rect x="{left}" y="{yy}" width="{bar:.2f}" height="16" rx="2" fill="{COLORS[i]}"/>')
            parts.append(f'<text x="{left+bar+5:.2f}" y="{yy+12}" font-family="sans-serif" font-size="11" fill="#0f172a">{mean:.3f}</text>')
    parts.append('</svg>')
    path.write_text("\n".join(parts)+"\n", encoding="utf-8")


def render(folder):
    meta = json.loads((folder/"metadata.json").read_text())
    with (folder/"summary.csv").open(newline="", encoding="utf-8") as f:
        rows = {(row["mode"], row["operation"]): row for row in csv.DictReader(f)}
    assert set(rows) == {(m, op) for m in MODES for op in OPS}
    lines = ["# Lab 2 performance results", "", f"Measured commit: `{meta['commit']}`.",
             f"Run ID: {meta['run_id']}. Platform: {meta['platform']}; Python {meta['python']}; logical CPUs: {meta['cpu_count']}.",
             "", "Three fresh five-container deployments on the same host. Each uses the same sequential workload and warm-up, persistent SQLite storage and replication. Times are client-observed HTTP round trips in milliseconds, not server CPU times.",
             "", "| Configuration | Lookup cache | Invalidation callbacks |", "| --- | --- | --- |",
             "| Cache enabled | LRU, capacity 16 | Enabled |", "| Cache disabled | Off | Enabled |",
             "| Unfenced control | Off | Disabled (experiment only) |",
             "", "| Operation | Configuration | N | Mean (ms) | Median (ms) | P95 (ms) |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for op, name in OPS.items():
        for mode in MODES:
            row = rows[mode,op]
            lines.append(f"| {name} | {LABELS[mode]} | {row['n']} | {float(row['mean_ms']):.3f} | {float(row['median_ms']):.3f} | {float(row['p95_ms']):.3f} |")
    def mean(mode, op):
        return float(rows[mode,op]["mean_ms"])
    hit = mean("cache_enabled","lookup")
    uncached = mean("cache_disabled","lookup")
    overhead = mean("cache_disabled","catalog_update")-mean("unfenced_control","catalog_update")
    reduction = (1-hit/uncached)*100 if uncached else 0
    speedup = uncached/hit if hit else 0
    lines += ["", "## Interpretation", "",
              f"- Warm lookup: {hit:.3f} ms with caching versus {uncached:.3f} ms without caching; {reduction:.1f}% lower mean latency (negative indicates slower), ratio {speedup:.2f}x.",
              f"- Purchase: {mean('cache_enabled','purchase'):.3f} ms with cache versus {mean('cache_disabled','purchase'):.3f} ms without. Purchases always bypass the cache and still perform replicated writes.",
              f"- Estimated consistency overhead: {overhead:+.3f} ms per direct catalog update, comparing cache-disabled deployments with and without invalidation callbacks. This difference includes callback and fence-journal work plus run-to-run noise; it is not a direct isolated callback measurement.",
              f"- First lookup after purchase: {mean('cache_enabled','post_purchase_lookup'):.3f} ms. First lookup after direct update: {mean('cache_enabled','post_update_lookup'):.3f} ms. Both are verified cache misses.",
              "- Topic search is not cached; variation reflects transport and measurement noise.",
              "- All trials assert correct stock and prices after each write, correct cache disposition, and equality of both catalog and order replicas.",
              "", "## Figures", "", "![Read latency](reads.svg)", "", "![Write latency](writes.svg)", "",
              "## Limits and reproduction", "", "Single-host Docker, sequential requests, seven books and one run per mode in fixed order; these results do not establish throughput, scalability or statistical significance. Host scheduling, startup order and disk I/O affect measurements. P95 uses the nearest-rank method. The warm hit workload deliberately measures best-case repeated lookups, not a general workload hit ratio.",
              "", "Reproduce from the repository root with ports 5100–5104 free: `python scripts/benchmark_lab2.py` then `python scripts/render_benchmark.py`. Each trial creates and deletes only its temporary Compose project. The unfenced override must never be used with a live cache.",
              "", "Raw samples: [raw.csv](raw.csv). Summary: [summary.csv](summary.csv). Environment: [metadata.json](metadata.json).", ""]
    (folder/"results.md").write_text("\n".join(lines),encoding="utf-8")
    plot(folder/"reads.svg","Lookup and search latency",("lookup","search","post_purchase_lookup","post_update_lookup"),rows)
    plot(folder/"writes.svg","Purchase and update latency",("purchase","catalog_update"),rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("docs/performance"))
    render(parser.parse_args().input)
