#!/usr/bin/env python3
"""
Test units utilities

File: tests/utils/test_units.py

Copyright 2026 NeuroML contributors
"""

import math

import pytest

from pyneuroml.utils.units import (
    convert_to_units,
    get_value_in_si,
    split_nml2_quantity,
)


@pytest.mark.parametrize(
    "quantity, expected",
    [
        ("-60mV", (-60.0, "mV")),
        ("1 mV", (1.0, "mV")),
        ("1e-3 s", (0.001, "s")),
        ("0.5degC", (0.5, "degC")),
        ("10", (10.0, "")),
    ],
)
def test_split_nml2_quantity(quantity, expected):
    """Test splitting valid quantities into magnitude and unit"""
    assert split_nml2_quantity(quantity) == expected


@pytest.mark.parametrize("quantity", ["mV", "", "abc"])
def test_split_nml2_quantity_without_number(quantity):
    """Test that a quantity without a leading number raises instead of hanging"""
    with pytest.raises(ValueError):
        split_nml2_quantity(quantity)


def test_get_value_in_si():
    """Test conversion to SI units"""
    assert math.isclose(get_value_in_si("-60mV"), -0.06)
    assert math.isclose(get_value_in_si("0.5degC"), 273.65)
    assert get_value_in_si("10") == 10.0
    assert get_value_in_si("1foo") is None


def test_convert_to_units():
    """Test conversion between NeuroML units"""
    assert math.isclose(convert_to_units("-60mV", "V"), -0.06)
    assert math.isclose(convert_to_units("1ms", "s"), 0.001)
    assert math.isclose(convert_to_units("10degC", "K"), 283.15)
    assert math.isclose(convert_to_units("300K", "degC"), 26.85)
    with pytest.raises(Exception, match="Dimensions of units"):
        convert_to_units("1mV", "ms")


@pytest.mark.parametrize(
    "quantity, unit",
    [("1mV", "foo"), ("1foo", "mV"), ("5", "mV")],
)
def test_convert_to_units_unknown_unit(quantity, unit):
    """Test that unknown units raise a clear error"""
    with pytest.raises(ValueError, match="not a known NeuroML unit"):
        convert_to_units(quantity, unit)
