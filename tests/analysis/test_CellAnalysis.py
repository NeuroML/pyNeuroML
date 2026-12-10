#!/usr/bin/env python3
"""
Tests for the CellAnalysis module

File: tests/analysis/test_CellAnalysis.py

Copyright 2026 NeuroML contributors
"""

import contextlib
import io
import os
import tempfile
import unittest

from pyneuroml.analysis.CellAnalysis import CellAnalysis, cell_analysis_runner

CELL_FILE = "tests/plot/L23-example/HL23PYR.cell.nml"


class TestCellAnalysis(unittest.TestCase):
    """Tests for CellAnalysis"""

    def test_cell_selection(self):
        """The single cell is selected, and unknown cell ids are rejected."""
        self.assertEqual(CellAnalysis(CELL_FILE).cell.id, "HL23PYR")
        self.assertEqual(CellAnalysis(CELL_FILE, cell_id="HL23PYR").cell.id, "HL23PYR")
        with self.assertRaises(ValueError):
            CellAnalysis(CELL_FILE, cell_id="not_a_cell")

    def test_channel_analysis(self):
        """The SVG is generated and the cell's channel info returned."""
        with tempfile.TemporaryDirectory() as tmpdir:
            analysis = CellAnalysis(CELL_FILE, target_directory=tmpdir)
            info = analysis.channel_analysis()
            self.assertTrue(
                os.path.isfile(os.path.join(tmpdir, "HL23PYR.cell.nml_channeldens.svg"))
            )
        self.assertIn("Ih", info)
        self.assertIn("specific_capacitance_apical_dendrite_group", info)

    def test_cli_runner(self):
        """pynml-cellanalysis writes a Markdown report linking to the SVG."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = cell_analysis_runner(nmlFile=CELL_FILE, targetDirectory=tmpdir)
            self.assertEqual(md_file, os.path.join(tmpdir, "HL23PYR.cell.nml.md"))
            self.assertEqual(
                sorted(os.listdir(tmpdir)),
                ["HL23PYR.cell.nml.md", "HL23PYR.cell.nml_channeldens.svg"],
            )
            with open(md_file, encoding="utf-8") as f:
                report = f.read()

        self.assertIn("# Cell: HL23PYR", report)
        self.assertIn("## Summary", report)
        # image linked with a path relative to the report
        self.assertIn(
            "![HL23PYR.cell.nml_channeldens.svg](HL23PYR.cell.nml_channeldens.svg)",
            report,
        )
        # channel density table, including a non uniform density
        self.assertIn("| Ih_apical | Ih | hcn | ChannelDensityNonUniform |", report)
        self.assertIn("| E K | -85 mV |", report)

    def test_show_report_outside_notebook(self):
        """Outside a notebook, the report is printed as Markdown text."""
        with tempfile.TemporaryDirectory() as tmpdir:
            analysis = CellAnalysis(CELL_FILE, target_directory=tmpdir)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                analysis.show_report()
        self.assertIn("# Cell: HL23PYR", out.getvalue())
        self.assertIn("Image: ", out.getvalue())
