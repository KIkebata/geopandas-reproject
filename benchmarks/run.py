"""Measure eager, end-to-end calls. Run from a script for Windows spawn."""

import argparse
import csv
import random
import threading
import time
from pathlib import Path


def configurations(full):
    variants = [("stock", 1, False), ("serial", 1, True)]
    for repair in (False, True):
        for jobs in (2, 4, 8) if full else (4,):
            variants.extend((name, jobs, repair) for name in ("threads", "processes"))
        variants.append(("dask", 4, repair))
    return variants


def measure(frame, method, jobs, repair):
    import dask_geopandas as dg
    import psutil

    from geopandas_reproject import to_crs

    process = psutil.Process()
    stop = threading.Event()
    base = process.memory_info().rss
    peak = [base]

    def sample():
        while not stop.is_set():
            total = process.memory_info().rss
            for child in process.children(recursive=True):
                try:
                    total += child.memory_info().rss
                except psutil.NoSuchProcess:
                    pass
            peak[0] = max(peak[0], total)
            stop.wait(0.02)

    monitor = threading.Thread(target=sample)
    monitor.start()
    opt = "iterative" if repair else None
    try:
        start = time.perf_counter()
        if method == "stock":
            output = frame.to_crs(4326)
        elif method == "dask":
            partitioned = dg.from_geopandas(frame, npartitions=jobs, sort=False)
            if repair:
                graph = partitioned.map_partitions(
                    to_crs,
                    epsg=4326,
                    repair_method=opt,
                    meta=frame.iloc[:0].to_crs(4326),
                )
            else:
                graph = partitioned.to_crs(epsg=4326)
            output = graph.compute(scheduler="threads", num_workers=jobs)
        else:
            backend = "processes" if method == "processes" else "threads"
            output = to_crs(
                frame, epsg=4326, n_jobs=jobs, backend=backend, repair_method=opt
            )
        elapsed = time.perf_counter() - start
        peak[0] = max(peak[0], process.memory_info().rss)
    finally:
        stop.set()
        monitor.join()
    return output, elapsed, peak[0] / 2**20, (peak[0] - base) / 2**20


def main():
    import numpy as np
    from crowns import crowns

    import shapely

    from geopandas_reproject import to_crs

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--trials", type=int, default=7)
    cli.add_argument(
        "--cases",
        nargs="+",
        default=[
            "10000:sparse",
            "1000:sparse",
            "30000:sparse",
            "1000:clear",
            "1000:concentrated",
            "1000:skewed",
        ],
    )
    args = cli.parse_args()
    fields = [
        "size",
        "scenario",
        "vertices",
        "invalid",
        "method",
        "jobs",
        "repair",
        "trial",
        "seconds",
        "peak_rss_mib",
        "increase_rss_mib",
    ]
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fields)
        writer.writeheader()
        for case in args.cases:
            size, scenario = case.split(":")
            frame = crowns(int(size), scenario)
            assert frame.is_valid.all()
            raw = frame.to_crs(4326)
            valid = raw.is_valid.to_numpy()
            fixed = to_crs(frame, 4326, repair_method="iterative")
            assert fixed.is_valid.all()
            refs = {
                False: shapely.to_wkb(raw.geometry.array),
                True: shapely.to_wkb(fixed.geometry.array),
            }
            assert np.array_equal(refs[False][valid], refs[True][valid])
            counts = int(shapely.get_num_coordinates(frame.geometry.array).sum())
            del raw, fixed
            variants = configurations(scenario == "sparse")
            for trial in range(args.trials):
                order = list(variants)
                random.Random(781 + trial).shuffle(order)
                for method, jobs, repair in order:
                    result, elapsed, rss, extra = measure(frame, method, jobs, repair)
                    if (
                        result.crs.to_epsg() != 4326
                        or not result.index.equals(frame.index)
                        or not np.array_equal(
                            shapely.to_wkb(result.geometry.array), refs[repair]
                        )
                    ):
                        raise AssertionError((case, method, jobs, repair))
                    del result
                    writer.writerow(
                        dict(
                            zip(
                                fields,
                                [
                                    size,
                                    scenario,
                                    counts,
                                    int((~valid).sum()),
                                    method,
                                    jobs,
                                    repair,
                                    trial + 1,
                                    round(elapsed, 6),
                                    round(rss, 2),
                                    round(extra, 2),
                                ],
                            )
                        )
                    )
                    f.flush()
                print(case, "trial", trial + 1, flush=True)


if __name__ == "__main__":
    main()
