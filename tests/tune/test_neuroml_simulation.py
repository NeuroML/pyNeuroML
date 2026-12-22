"""
Tests for NeuroMLSimulation

File: tests/tune/test_neuroml_simulation.py
"""

import unittest
from unittest import mock

from pyneuroml.tune.NeuroMLSimulation import NeuroMLSimulation


class TestNeuroMLSimulation(unittest.TestCase):
    """Test NeuroMLSimulation"""

    @mock.patch("matplotlib.pyplot.show")
    def test_show_before_go_warns(self, _show):
        """Calling show() before go() should log a readable warning"""
        sim = NeuroMLSimulation("ref", "model.nml", "target")

        with self.assertLogs(
            "pyneuroml.tune.NeuroMLSimulation", level="WARNING"
        ) as logs:
            sim.show()

        self.assertEqual(
            logs.records[0].getMessage(), "First you have to 'go()' the simulation."
        )
