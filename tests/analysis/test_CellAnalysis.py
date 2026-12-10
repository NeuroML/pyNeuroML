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

from .test_channel_density_plots import _make_cell, _write_doc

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
                os.path.isfile(
                    os.path.join(
                        tmpdir,
                        "HL23PYR_analysis_files",
                        "HL23PYR.cell.nml_channeldens.svg",
                    )
                )
            )
        self.assertIn("Ih", info)
        self.assertIn("specific_capacitance_apical_dendrite_group", info)

    def test_cli_runner(self):
        """pynml-cellanalysis writes a Markdown report linking to the SVG."""
        with tempfile.TemporaryDirectory() as tmpdir:
            md_file = cell_analysis_runner(
                nmlFile=CELL_FILE, targetDirectory=tmpdir, noChannelInfo=True
            )
            self.assertEqual(md_file, os.path.join(tmpdir, "HL23PYR.cell.nml.md"))
            self.assertEqual(
                sorted(os.listdir(tmpdir)),
                ["HL23PYR.cell.nml.md", "HL23PYR_analysis_files"],
            )
            self.assertEqual(
                os.listdir(os.path.join(tmpdir, "HL23PYR_analysis_files")),
                ["HL23PYR.cell.nml_channeldens.svg"],
            )
            with open(md_file, encoding="utf-8") as f:
                report = f.read()

        self.assertIn("# Cell: HL23PYR", report)
        self.assertIn("## Summary", report)
        # image linked with a path relative to the report
        self.assertIn(
            "![HL23PYR.cell.nml_channeldens.svg]"
            "(HL23PYR_analysis_files/HL23PYR.cell.nml_channeldens.svg)",
            report,
        )
        # channel density table, including a non uniform density
        self.assertIn("| Ih_apical | Ih | hcn | ChannelDensityNonUniform |", report)
        self.assertIn("| E K | -85 mV |", report)

    def test_show_report_outside_notebook(self):
        """Outside a notebook, the report is printed as Markdown text."""
        with tempfile.TemporaryDirectory() as tmpdir:
            analysis = CellAnalysis(
                CELL_FILE, target_directory=tmpdir, include_channel_info=False
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                analysis.show_report()
        self.assertIn("# Cell: HL23PYR", out.getvalue())
        self.assertIn("Image: ", out.getvalue())

    def test_cli_runner_default_target_directory(self):
        """By default the report is written next to the NeuroML file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            nml_file = _write_doc(tmpdir, [_make_cell()])
            md_file = cell_analysis_runner(nmlFile=nml_file, noChannelInfo=True)
            self.assertEqual(md_file, os.path.join(tmpdir, "test_cd.nml.md"))
            self.assertEqual(
                sorted(os.listdir(tmpdir)),
                ["test_cd.nml", "test_cd.nml.md", "test_cell_analysis_files"],
            )
            self.assertTrue(
                os.path.isfile(
                    os.path.join(
                        tmpdir,
                        "test_cell_analysis_files",
                        "test_cd.nml_channeldens.svg",
                    )
                )
            )

    def test_collapsible_tables(self):
        """Tables are in a collapsed <details> section under the plot."""
        with tempfile.TemporaryDirectory() as tmpdir:
            nml_file = _write_doc(tmpdir, [_make_cell()])
            md_file = cell_analysis_runner(nmlFile=nml_file, noChannelInfo=True)
            with open(md_file, encoding="utf-8") as f:
                report = f.read()

        # collapsed by default: no "open" attribute
        self.assertNotIn("<details open", report)
        self.assertEqual(report.count("<details>"), 1)
        self.assertIn("<summary>More info</summary>", report)
        # the plot stays visible, and all the tables are inside the section
        details = report[report.index("<details>") : report.index("</details>")]
        self.assertLess(report.index("channeldens.svg)"), report.index("<details>"))
        self.assertIn("| Id | Ion channel |", details)
        self.assertIn("### Conductance density ranges", details)
        self.assertIn("### Reversal potentials and capacitances", details)

    def test_channel_info(self):
        """The Channel info section has plots for each channel with gates."""
        with tempfile.TemporaryDirectory() as tmpdir:
            analysis = CellAnalysis(
                "tests/HH_example_cell.nml", target_directory=tmpdir, temperature=10
            )
            blocks = analysis.channel_info_blocks()
            figures = sorted(
                os.path.basename(content)
                for kind, content in blocks
                if kind == "image" and os.path.isfile(content)
            )
            # nothing should be written to the working directory
            self.assertFalse(os.path.exists("na_channel.i_peak.dat"))

        markdown = "\n".join(content for kind, content in blocks if kind == "markdown")
        self.assertIn("## Channel info", markdown)
        self.assertIn("T = 10 degC", markdown)
        self.assertIn("**Conductance:** g = gmax * na_m<sup>3</sup> * na_h", markdown)
        # passive channel: no plots
        self.assertIn("Passive channel (no gates)", markdown)
        # one figure (2x2 grid of plots) per gated channel
        self.assertEqual(figures, ["k_channel.png", "na_channel.png"])
