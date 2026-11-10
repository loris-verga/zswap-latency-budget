import json

import matplotlib.pyplot as plt
import pandas as pd


def load_histograms(path):
    """Read a bpftrace -f json file whose histograms are keyed by cgroup id
    ({"@compress_ns": {"<cgroup id>": [buckets]}}, one JSON object per line)
    and return one row per bucket: operation, cgroup_id, min_ns, max_ns, count."""
    rows = []
    with open(path) as f:
        for line in f:
            event = json.loads(line)
            if event["type"] != "hist":
                continue
            for name, per_cgroup in event["data"].items():
                operation = name.removeprefix("@").removesuffix("_ns")
                for cgroup_id, buckets in per_cgroup.items():
                    for bucket in buckets:
                        rows.append({
                            "operation": operation,
                            "cgroup_id": int(cgroup_id),
                            "min_ns": bucket["min"],
                            "max_ns": bucket["max"] + 1,
                            "count": bucket["count"],
                        })
    return pd.DataFrame(rows)


def add_cgroup_names(df, path):
    """Add a "name" column to df by joining its cgroup_id with the cgroups.csv
    file written in the VM (cgroup_id,name; the root cgroup has an empty name)."""
    cgroups = pd.read_csv(path, keep_default_na=False)
    cgroups["name"] = cgroups["name"].replace("", "/ (root)")
    df = df.merge(cgroups, on="cgroup_id", how="left")
    # a cgroup deleted before the list was saved has no name
    # should not happen 
    df["name"] = df["name"].fillna("unknown")
    # id 0: zswap page not charged to any cgroup (null memcg read as 0)
    df.loc[df["cgroup_id"] == 0, "name"] = "no cgroup (id 0)"
    return df


def short(ns):
    """256 -> "256", 1024 -> "1K", as bpftrace labels its buckets."""
    return f"{ns // 1024}K" if ns >= 1024 else str(ns)


def plot_histograms(df):
    """One bar chart per cgroup and operation: % of operations in each duration bucket."""
    df = df.copy()
    df["bucket"] = df["min_ns"].map(short) + "–" + df["max_ns"].map(short)
    df["percent"] = 100 * df["count"] / df.groupby(["operation", "name"])["count"].transform("sum")

    for (name, operation), d in df.groupby(["name", "operation"]):
        plt.bar(d["bucket"], d["percent"])
        plt.title(f"cgroup {name}, {operation}")
        plt.xlabel("duration (ns)")
        plt.ylabel("% of operations")
        plt.xticks(rotation=45)
        plt.show()
