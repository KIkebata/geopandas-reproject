"""Bind local grid references to the resources used for this transformation."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from pyproj import CRS, datadir, network

from ._typing import GridConfig

_GRID_SYNTAX = re.compile(
    r'PARAMETERFILE|PROJ4_GRIDS|"parameters"|(?:nadgrids|geoidgrids|grids)\s*='
    r"|PROJ-based operation method:",
    re.IGNORECASE,
)
# PROJ arguments use double quotes around values containing spaces and double
# embedded quotes. Match whole tokens so a quoted title cannot introduce a step.
_TOKEN = re.compile(r'(?:[^\s"]|"(?:[^"]|"")*")+')


def _comma_safe_path(path: Path, user_dir: str) -> str:
    """Publish a content-addressed grid when its absolute path contains a comma.

    PROJ splits grid lists on every comma, including commas inside quotes.
    Completed copies are immutable so a serialized CRS can use the same bytes
    after the original working directory or source file changes.
    """
    cache = Path(
        os.environ.get("GEOPANDAS_REPROJECT_GRID_CACHE")
        or Path(user_dir) / "geopandas-reproject"
    ).absolute()
    if "," in str(cache):
        raise ValueError("Set GEOPANDAS_REPROJECT_GRID_CACHE to a comma-free directory")
    try:
        source = path.open("rb")
    except (FileNotFoundError, NotADirectoryError):
        # Leave optional/missing-grid handling and error priority to PROJ.
        key = hashlib.sha256(os.fsencode(path)).hexdigest()
        return (cache / f"missing-{key}").as_posix()
    with source:
        cache.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        staging = tempfile.NamedTemporaryFile(dir=cache, delete=False)
        tmp = Path(staging.name)
        try:
            with staging:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    staging.write(chunk)
            dest = cache / (digest.hexdigest() + path.suffix)
            if not dest.exists():
                try:
                    tmp.replace(dest)
                except PermissionError:
                    if not dest.is_file():  # A concurrent publisher may have won.
                        raise
            return dest.as_posix()
        finally:
            tmp.unlink(missing_ok=True)


def _grid_list(
    value: str, cwd: Path, search: list[Path], user_dir: str, offline_dir: Path | None
) -> str:
    """Bind explicit local paths and existing files in PROJ search order."""
    names = value.split(",")
    for i, name in enumerate(names):
        filename = name.removeprefix("@")
        if not filename or filename == "null" or "://" in filename:
            continue
        if filename.startswith(("./", "../", ".\\", "..\\")):
            path = cwd / filename
        elif Path(filename).is_absolute() or filename.startswith("~"):
            continue
        else:
            path = next(
                (p / filename for p in search if (p / filename).is_file()), None
            )
            if path is None:
                if offline_dir is None:
                    continue  # Leave database aliases and online lookups to PROJ.
                # PROJ may know a local file by an alternative name. Ask for the
                # individual, required name: grid metadata treats '@' literally.
                quoted = filename.replace('"', '""')
                lookup = CRS(f'+proj=longlat +ellps=WGS84 +nadgrids="{quoted}"')
                op = lookup.coordinate_operation
                info = next(iter(op.grids), None) if op else None
                path = (
                    cwd / info.full_name
                    if info and info.available and info.full_name
                    else offline_dir / filename
                )
        absolute = path.as_posix()
        if "," in absolute:
            absolute = _comma_safe_path(path, user_dir)
        names[i] = ("@" if name.startswith("@") else "") + absolute
    return ",".join(names)


def worker_crs_definition(crs: CRS, settings: GridConfig | None = None) -> str:
    """Bind local grids in CRS parameters and embedded PROJ pipelines.

    Parameters
    ----------
    crs : pyproj.CRS
        Source or destination CRS supplied by the caller.
    settings : tuple of (str, str, bool), optional
        Snapshot of the parent's PROJ search paths, user directory and network
        flag. Explicit dot-relative filenames are resolved against the working
        directory. Bare local files are resolved in PROJ's search order.

    Returns
    -------
    str
        Definition shared by workers and retained as output CRS metadata.
    """
    if not _GRID_SYNTAX.search(crs.srs):
        return crs.srs
    directory = Path.cwd()
    raw_dirs = datadir.get_data_dir()
    data_dir = settings[0] if settings else raw_dirs
    if settings is None:
        user_dir = datadir.get_user_data_dir()  # pyright: ignore[reportPrivateImportUsage]
        online = network.is_network_enabled()  # pyright: ignore[reportPrivateImportUsage]
    else:
        _, user_dir, online = settings
    search = [directory / p for p in [*data_dir.split(os.pathsep), user_dir]]
    # An absent optional name must still resolve against this directory when
    # the output is read back after chdir. Online grids retain PROJ semantics.
    offline_dir = (
        next(
            (
                directory / p
                for p in raw_dirs.split(os.pathsep)
                if not Path(p).is_absolute()
            ),
            None,
        )
        if not online
        else None
    )

    def bind_token(match: re.Match[str]) -> str:
        token = match.group()
        key, sep, value = token.partition("=")
        if not sep or key.removeprefix("+") not in {"grids", "geoidgrids", "nadgrids"}:
            return token
        unquoted = value[1:-1].replace('""', '"') if value.startswith('"') else value
        bound = _grid_list(unquoted, directory, search, user_dir, offline_dir)
        if bound == unquoted:
            return token
        if any(c.isspace() or c == '"' for c in bound):
            bound = '"' + bound.replace('"', '""') + '"'
        return key + "=" + bound

    definition = crs.to_json_dict()
    pending: list[object] = [definition]
    changed = False
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            pending.extend(node.values())
            for param in node.get("parameters", []):
                value = param.get("value")
                if isinstance(value, str):
                    param["value"] = _grid_list(
                        value, directory, search, user_dir, offline_dir
                    )
                    changed |= value != param["value"]
            method = node.get("method", {})
            name = method.get("name", "")
            if name.startswith("PROJ-based operation method:"):
                method["name"] = _TOKEN.sub(bind_token, name)
                changed |= method["name"] != name
    return json.dumps(definition) if changed else crs.srs
