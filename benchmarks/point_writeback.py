"""Paired ABBA/BAAB timings of the 0.1.11 and 0.1.12 MultiPoint paths."""

import argparse
import importlib
import json
import random
import sys
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from paired_releases import (
    from_wheel,
    multipoint_layer,
    paired_differences,
    summarize_differences,
)

import pyproj
import shapely


def run(packages, seed):
    old, new = packages
    worker = importlib.import_module(new.__name__ + "._worker")
    legacy = importlib.import_module(old.__name__ + "._worker")._project_uniform_points
    current = worker._project_uniform_points
    frame = multipoint_layer(6677)
    data = np.asarray(frame.array)
    transformer = pyproj.Transformer.from_crs(6677, 4326, always_xy=True)
    xy = shapely.get_coordinates(data, include_z=True)
    axes = transformer.transform(*xy.T)
    stacked = np.asarray(axes).T
    contiguous = np.ascontiguousarray(stacked)
    scratch = np.empty_like(xy)
    expected = frame.to_crs(4326).to_wkb().to_numpy()
    rng = random.Random(seed)

    def writeback():
        for column, values in zip(scratch.T, axes, strict=True):
            np.copyto(column, values)
        return scratch

    def public(method):
        worker._project_uniform_points = method
        return new.to_crs(frame, 4326).array

    def verify(out):
        np.testing.assert_array_equal(shapely.to_wkb(out), expected)

    try:
        samples = {
            "release_us": paired_differences(
                [
                    lambda: old.to_crs(frame, 4326).array,
                    lambda: new.to_crs(frame, 4326).array,
                ],
                verify,
                32,
                1,
                rng,
            ),
            "switch_only_point_path_us": paired_differences(
                [lambda: public(legacy), lambda: public(current)], verify, 32, 1, rng
            ),
            "pack_only_us": paired_differences(
                [lambda: np.asarray(axes).T, writeback],
                lambda out: np.testing.assert_array_equal(out, contiguous),
                32,
                16,
                rng,
            ),
            "rebuild_only_us": paired_differences(
                [
                    lambda: shapely.set_coordinates(data.copy(), stacked),
                    lambda: shapely.set_coordinates(data.copy(), contiguous),
                ],
                verify,
                32,
                1,
                rng,
            ),
        }
        worker._project_uniform_points = current

        def same():
            return new.to_crs(frame, 4326).array

        samples["identical_release_us"] = paired_differences(
            [same, same], verify, 32, 1, rng
        )
        return samples
    finally:
        worker._project_uniform_points = current


def trial(wheels, seed):
    with TemporaryDirectory() as tmp:
        sys.path.insert(0, tmp)
        try:
            packages = [from_wheel(Path(tmp), w)[1] for w in wheels]
            return run(packages, seed)
        finally:
            sys.path.remove(tmp)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--wheels", type=Path, nargs=2, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    seeds = [702, 703, 704]
    with get_context("spawn").Pool(1, maxtasksperchild=1) as pool:
        runs = pool.starmap(trial, [(args.wheels, seed) for seed in seeds], chunksize=1)
    results = summarize_differences(runs)
    print(results, flush=True)
    report = dict(proj=pyproj.proj_version_str, seeds=seeds, summary=results, runs=runs)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
