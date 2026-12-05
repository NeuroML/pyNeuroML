"""Check that Zarr conversion preserves simulation traces, not just groups."""

import numpy as np
import pytest
import zarr
from numpy.testing import assert_array_equal

from pyneuroml.utils.zarr import data_files_to_zarr


@pytest.mark.parametrize("columns", [None, [2]])
def test_zarr_preserves_arrays(tmp_path, monkeypatch, columns):
    """Selected columns from each input must survive reopening the store."""
    monkeypatch.chdir(tmp_path)
    inputs = {}
    for index, name in enumerate(["voltage.dat", "current.dat"]):
        values = np.array([[0, -0.06, 1], [0.1, -0.04, 2], [0.2, 0.02, 3]])
        values[:, 1:] += index
        np.savetxt(name, values)
        inputs[name] = values
    data_files_to_zarr(list(inputs), "traces.zarr", columns=columns)
    store = zarr.open("traces.zarr", mode="r")
    assert set(store.group_keys()) == set(inputs)
    for name, values in inputs.items():
        group = store[name]
        assert_array_equal(group["time"][:], values[:, 0])
        selected = columns if columns is not None else [1, 2]
        assert set(group.array_keys()) == {"time"} | {
            f"{name}_{column}" for column in selected
        }
        for column in selected:
            assert_array_equal(group[f"{name}_{column}"][:], values[:, column])


def test_zarr_overwrite_preserves_or_replaces_values(tmp_path, monkeypatch):
    """Refusing an overwrite must preserve existing arrays exactly."""
    monkeypatch.chdir(tmp_path)
    original = np.array([[0, -0.06], [0.1, -0.04]])
    replacement = np.array([[0, 1, 2], [0.2, 3, 4], [0.4, 5, 6]])
    np.savetxt("trace.dat", original)
    data_files_to_zarr("trace.dat", "traces.zarr")
    np.savetxt("trace.dat", replacement)
    with pytest.raises(FileExistsError):
        data_files_to_zarr("trace.dat", "traces.zarr")
    group = zarr.open("traces.zarr", mode="r")["trace.dat"]
    assert_array_equal(group["time"][:], original[:, 0])
    assert_array_equal(group["trace.dat_1"][:], original[:, 1])
    data_files_to_zarr("trace.dat", "traces.zarr", overwrite=True)
    group = zarr.open("traces.zarr", mode="r")["trace.dat"]
    assert_array_equal(group["time"][:], replacement[:, 0])
    for column in [1, 2]:
        assert_array_equal(group[f"trace.dat_{column}"][:], replacement[:, column])
