"""Compare release wheels on identical inputs, in one interpreter and CPU context."""

import argparse
import importlib
import json
import platform
import random
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import perf_counter, perf_counter_ns
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from crowns import crowns

import geopandas as gpd
import pyproj
import shapely


def from_wheel(directory, wheel):
    release = wheel.name.split("-")[1]
    alias = "release_" + release.replace(".", "_")
    package = directory / alias
    package.mkdir()
    with ZipFile(wheel) as archive:
        for member in archive.namelist():
            if Path(member).parent == Path("geopandas_reproject") and member.endswith(
                ".py"
            ):
                (package / Path(member).name).write_bytes(archive.read(member))
    return release, importlib.import_module(alias)


def measure(methods, repeats, verify):
    rng = random.Random(781)
    samples = {name: [] for name in methods}
    order = list(methods)
    for trial in range(repeats + 1):
        rng.shuffle(order)
        for name in order:
            start = perf_counter()
            result = methods[name]()
            elapsed = (perf_counter() - start) * 1000
            verify(result)
            del result
            if trial:
                samples[name].append(elapsed)
    return {
        name: dict(
            samples_ms=times,
            quartiles_ms=np.percentile(times, [25, 50, 75]).tolist(),
        )
        for name, times in samples.items()
    }


def paired_differences(methods, verify, blocks, batch, rng):
    """Time balanced blocks and return candidate minus baseline in microseconds."""
    differences = []
    for block in range(blocks + 1):
        times = [[], []]
        first = rng.randrange(2)
        for which in (first, 1 - first, 1 - first, first):
            method = methods[which]
            total = 0
            for _ in range(batch):
                start = perf_counter_ns()
                out = method()
                total += perf_counter_ns() - start
                verify(out)
                del out
            times[which].append(total / batch / 1000)
        if block:
            differences.append(np.mean(times[1]) - np.mean(times[0]))
    return differences


def summarize_differences(runs):
    """Estimate the median paired difference and a within-process block interval."""
    rng = np.random.default_rng(7803)
    results = {}
    for key in runs[0]:
        values = np.array([r[key] for r in runs])
        # Resample groups of four consecutive blocks within each interpreter.
        groups = values.reshape(len(runs), -1, 4)
        draws = rng.integers(groups.shape[1], size=(10000, *groups.shape[:2]))
        boot = groups[np.arange(len(runs))[None, :, None], draws]
        results[key] = dict(
            median_us=float(np.median(values)),
            interval_us=np.percentile(
                np.median(boot, axis=(1, 2, 3)), [2.5, 97.5]
            ).tolist(),
            per_process_us=np.median(values, axis=1).tolist(),
        )
    return results


def multipoint_layer(crs):
    rows = np.arange(5000, dtype=float)
    xyz = np.column_stack([rows, rows * 0.2, np.full(len(rows), 9)])
    points = shapely.multipoints(
        shapely.points(xyz[:, None, :] + [[0, 0, 0], [1, 1, 1]])
    )
    return gpd.GeoSeries(points, crs=crs)


def run(packages, repeats):
    layer = crowns(10_000, "sparse")
    ordinary = layer.to_crs(4326)
    failed = ~ordinary.is_valid
    assert failed.sum() == 156
    reference = packages["0.1.6"].to_crs(layer, 4326, repair_method="iterative")
    expected = reference.geometry.to_wkb()
    methods = {}
    solves = {}
    src, dst = layer.crs, ordinary.crs
    forward = pyproj.Transformer.from_crs(src, dst, always_xy=True)
    reverse = pyproj.Transformer.from_crs(dst, src, always_xy=True)
    pairs = list(zip(layer.geometry[failed], ordinary.geometry[failed], strict=True))
    shells = np.asarray(layer.geometry.array[:313])
    raw_shells = np.asarray(ordinary.geometry.array[: len(shells)])
    shell_xy = shapely.get_coordinates(raw_shells)
    shell_wkb = shapely.to_wkb(raw_shells)
    del raw_shells
    for version, pkg in packages.items():
        if version == "0.1.5":
            continue
        for jobs in (1, 4):
            methods[f"{version}/{jobs}"] = lambda pkg=pkg, jobs=jobs: pkg.to_crs(
                layer, epsg=4326, repair_method="iterative", n_jobs=jobs
            )
        repair = importlib.import_module(f"{pkg.__name__}._repair").repair_geometry
        solves[version] = lambda repair=repair: [
            repair(a, b, src, dst, forward, reverse, 1e-6) for a, b in pairs
        ]
    repair_reference = expected[failed].to_numpy()
    del ordinary, reference

    def check_crowns(out):
        assert out.geometry.to_wkb().equals(expected)

    def check_solves(out):
        np.testing.assert_array_equal(shapely.to_wkb(out), repair_reference)

    report = {
        "crowns": measure(methods, repeats, check_crowns),
        "isolated_serial_repairs": measure(solves, repeats, check_solves),
    }
    contention = {}
    instrumented = {}

    class TimedLock:
        def __init__(self):
            self.lock = Lock()
            self.wait = self.held = 0.0

        def __enter__(self):
            start = perf_counter()
            self.lock.acquire()
            self.entered = perf_counter()
            self.wait += self.entered - start

        def __exit__(self, *args):
            self.held += perf_counter() - self.entered
            self.lock.release()

    for version in solves:
        api = importlib.import_module(f"{packages[version].__name__}.api")
        contention[version] = {"wait_ms": [], "held_ms": []}

        def timed_lock(version=version, api=api):
            lock = TimedLock()
            with patch.object(api, "Lock", lambda: lock):
                out = methods[f"{version}/4"]()
            contention[version]["wait_ms"].append(lock.wait * 1000)
            contention[version]["held_ms"].append(lock.held * 1000)
            return out

        instrumented[version] = timed_lock
    measure(instrumented, repeats, check_crowns)
    report["repair_lock"] = {
        f"{v}/{label}": {
            "samples_ms": values[1:],
            "quartiles_ms": np.percentile(values[1:], [25, 50, 75]).tolist(),
        }
        for v, group in contention.items()
        for label, values in group.items()
    }
    # Counterfactual timings apply only to these fixed Japanese coordinates.
    # Keep the wheel unmodified and check every variant against the reference.
    old_lattice = importlib.import_module(f"{packages['0.1.6'].__name__}._lattice")
    lattice = importlib.import_module(f"{packages['0.1.7'].__name__}._lattice")

    def without_wrap():
        with patch.multiple(
            lattice,
            _match_longitude_branch=lambda *a: None,
            _changed_wrap=lambda *a: False,
        ):
            return solves["0.1.7"]()

    def previous_search():
        with patch.object(lattice, "_nearby_pairs", old_lattice._nearby_pairs):
            return solves["0.1.7"]()

    report["repair_diagnostics_017"] = measure(
        {
            "full": solves["0.1.7"],
            "without_wrap": without_wrap,
            "016_search": previous_search,
        },
        repeats,
        check_solves,
    )

    def rebuild_shells():
        offsets = np.empty(len(shells) + 1, dtype=np.intp)
        offsets[0] = 0
        np.cumsum(shapely.get_num_coordinates(shells), out=offsets[1:])
        return shapely.from_ragged_array(
            shapely.GeometryType.POLYGON,
            shell_xy,
            (offsets, np.arange(len(shells) + 1)),
        )

    report["shell_rebuild_313"] = measure(
        {
            "set_coordinates": lambda: shapely.set_coordinates(shells.copy(), shell_xy),
            "from_ragged_array": rebuild_shells,
        },
        max(repeats, 31),
        lambda out: np.testing.assert_array_equal(shapely.to_wkb(out), shell_wkb),
    )
    series = multipoint_layer(layer.crs)
    points = np.asarray(series.array)
    expected_points = series.to_crs(4326).to_wkb().to_numpy()

    def check_points(out):
        np.testing.assert_array_equal(shapely.to_wkb(out), expected_points)

    bulk = {}
    full = {}
    for version, pkg in packages.items():
        if version == "0.1.6":
            continue
        full[version] = lambda pkg=pkg: pkg.to_crs(series, epsg=4326).array
        worker = importlib.import_module(f"{pkg.__name__}._worker")
        if hasattr(worker, "_project_uniform_points"):
            bulk[version] = lambda worker=worker: worker._project_uniform_points(
                points, forward
            )
        else:
            bulk[version] = lambda worker=worker: worker._project(points, forward, 0)
    point_repeats = max(repeats, 31)
    report["multipoint"] = measure(full, point_repeats, check_points)
    report["multipoint_projection_only"] = measure(bulk, point_repeats, check_points)
    api = importlib.import_module(f"{packages['0.1.7'].__name__}.api")

    def without_precheck():
        with patch.object(api, "check_point_inputs", lambda *a: None):
            return full["0.1.7"]()

    report["multipoint_diagnostics_017"] = measure(
        {"full": full["0.1.7"], "without_precheck": without_precheck},
        point_repeats,
        check_points,
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--wheels",
        type=Path,
        nargs="+",
        required=True,
        help="Local 0.1.5, 0.1.6, 0.1.7 and candidate release wheels",
    )
    parser.add_argument("--repeats", type=int, default=11)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        sys.path.insert(0, tmp)
        try:
            packages = dict(from_wheel(Path(tmp), wheel) for wheel in args.wheels)
            if not {"0.1.5", "0.1.6", "0.1.7"} <= packages.keys():
                parser.error(
                    "the comparison requires the 0.1.5, 0.1.6 and 0.1.7 wheels"
                )
            results = run(packages, args.repeats)
        finally:
            sys.path.remove(tmp)
    report = dict(
        python=platform.python_version(),
        proj=pyproj.proj_version_str,
        pyproj=pyproj.__version__,
        shapely=shapely.__version__,
        geopandas=gpd.__version__,
        numpy=np.__version__,
        results=results,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, group in results.items():
        print(
            name, {key: round(val["quartiles_ms"][1], 3) for key, val in group.items()}
        )


if __name__ == "__main__":
    main()
