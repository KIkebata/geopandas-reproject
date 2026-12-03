"""Summarize end-to-end trials for each configuration."""

import argparse

import pandas as pd


def summarize(samples):
    keys = ["size", "scenario", "vertices", "invalid", "repair", "method", "jobs"]
    rows = samples.groupby(keys, as_index=False).agg(
        trials=("seconds", "count"),
        q25_s=("seconds", lambda v: v.quantile(0.25)),
        median_s=("seconds", "median"),
        q75_s=("seconds", lambda v: v.quantile(0.75)),
        median_peak_mib=("peak_rss_mib", "median"),
        max_peak_mib=("peak_rss_mib", "max"),
        median_increase_mib=("increase_rss_mib", "median"),
    )
    lookup = ["size", "scenario", "repair"]
    base = rows[rows.method.isin(["stock", "serial"])].set_index(lookup).median_s
    rows["speedup_vs_same_repair"] = [
        base.loc[key] / val
        for key, val in zip(rows.set_index(lookup).index, rows.median_s)
    ]
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("samples")
    cli.add_argument("summary")
    args = cli.parse_args()
    summarize(pd.read_csv(args.samples)).to_csv(
        args.summary, index=False, float_format="%.6f"
    )
