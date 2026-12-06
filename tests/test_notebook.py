"""Execute the public wheel API in a real ipykernel, including Windows spawn."""

import os
import sys
from textwrap import dedent

import pytest
from test_api import narrow


def test_real_kernel(tmp_path):
    pytest.importorskip("ipykernel")
    from jupyter_client import KernelManager

    if sys.platform == "win32":
        # ZMQ needs add_reader. Avoid a fallback selector thread at shutdown.
        from jupyter_core.utils import ensure_event_loop

        ensure_event_loop(prefer_selector_loop=True)

    km = KernelManager(
        kernel_name="python3", connection_file=str(tmp_path / "kernel.json")
    )
    km.start_kernel(
        cwd=str(tmp_path),
        env={
            **os.environ,
            "IPYTHONDIR": str(tmp_path / "ipython"),
            "JUPYTER_RUNTIME_DIR": str(tmp_path),
            "JUPYTER_CONFIG_DIR": str(tmp_path),
        },
    )
    client = km.blocking_client()
    client.start_channels()
    try:
        client.wait_for_ready(timeout=60)
        code = dedent(f"""
            import sys, os
            assert os.path.samefile(sys.executable, {sys.executable!r})
            import geopandas as gpd
            from shapely.geometry import box
            from geopandas_reproject import to_crs
            frame = gpd.GeoDataFrame(geometry=[box(0, 0, 1, 1)] * 20_001, crs=4326)
            for backend in ("threads", "processes", "threads"):
                out = to_crs(
                    frame, 3857, n_jobs=2, backend=backend, repair_method="iterative"
                )
                assert out.geometry.to_wkb().equals(
                    frame.to_crs(3857).geometry.to_wkb()
                )
            import warnings
            import shapely
            from geopandas_reproject import RepairWarning
            from shapely.geometry import Point
            circle = shapely.buffer(Point(-10000, -35000), 1, quad_segs=32)
            shapes = [circle] * 10_000
            shapes[-1] = shapely.from_wkb(bytes.fromhex({narrow().wkb_hex!r}))
            layer = gpd.GeoSeries(shapes, crs=6677)
            serial = to_crs(layer, 4326, repair_method="iterative")
            four = to_crs(layer, 4326, n_jobs=4, repair_method="iterative")
            assert four.to_wkb().equals(serial.to_wkb()) and four.is_valid.all()
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter("always", RepairWarning)
                out = to_crs(
                    layer, 4326, n_jobs=2, backend="processes",
                    repair_method="iterative", on_repair_failure="null",
                    max_shift_m=0,
                )
                assert out.isna().sum() == 1 and out.iloc[-1] is None
                assert out.iloc[:-1].to_wkb().equals(serial.iloc[:-1].to_wkb())
                assert sum(w.category is RepairWarning for w in seen) == 1
        """)
        reply = client.execute_interactive(code, timeout=90)
        assert reply["content"]["status"] == "ok", reply["content"]
    finally:
        client.stop_channels()
        km.shutdown_kernel(now=True)
