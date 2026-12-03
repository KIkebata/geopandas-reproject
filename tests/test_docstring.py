"""Check the installed public API, examples and annotations."""

import doctest
import inspect
from typing import get_type_hints

from geopandas_reproject import api, to_crs


def test_public_docstring():
    assert doctest.testmod(api, raise_on_error=True).attempted >= 1
    doc = inspect.getdoc(to_crs)
    parameters = doc.split("Parameters\n----------\n")[1].split("\n\nReturns")[0]
    names = [
        line.split(" : ")[0]
        for line in parameters.splitlines()
        if not line.startswith(" ")
    ]
    assert names == list(inspect.signature(to_crs).parameters)
    assert set(get_type_hints(to_crs)) == {*names, "return"}
