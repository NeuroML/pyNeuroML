#!/usr/bin/env python3
"""
Tests for channel density plot related methods

File: tests/analysis/test_channel_density_plots.py

Copyright 2023 NeuroML contributors
"""

import logging
import os
import re
import tempfile
import unittest
from unittest import mock

import neuroml
import neuroml.writers

from pyneuroml.analysis.ChannelDensityPlot import (
    generate_channel_density_plots,
    get_channel_densities,
    get_conductance_density_for_segments,
    plot_channel_densities,
)
from pyneuroml.pynml import read_neuroml2_file

logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)


class TestChannelDensityPlots(unittest.TestCase):
    """Tests for ChannelDensityPlot"""

    def test_get_channel_densities(self):
        """test get_channel_densities method."""
        cell_file = "tests/plot/L23-example/HL23PYR.cell.nml"
        cell = read_neuroml2_file(cell_file).cells[0]
        print(cell.id)
        channel_densities = get_channel_densities(cell)
        total_num = 0
        for channel, densities in channel_densities.items():
            total_num += len(densities)
        self.assertEqual(total_num, 22)

    def test_get_conductance_density_for_segments(self):
        """Test get_conductance_density_for_segments."""
        cell_file = "tests/plot/L23-example/HL23PYR.cell.nml"
        cell: neuroml.Cell = read_neuroml2_file(cell_file).cells[0]
        print(cell.id)
        channel_densities = get_channel_densities(cell)

        channel_densities_Im = channel_densities["Im"]
        data_Im = get_conductance_density_for_segments(cell, channel_densities_Im[0])
        soma_group = cell.get_all_segments_in_group("soma_group")
        self.assertEqual(data_Im[soma_group[0]], 3.06)
        self.assertEqual(data_Im[soma_group[-1]], 3.06)

        data_Im = get_conductance_density_for_segments(cell, channel_densities_Im[1])
        axon_group = cell.get_all_segments_in_group("axon_group")
        self.assertEqual(data_Im[axon_group[0]], 0.000000)

        channel_densities_Ih = channel_densities["Ih"]
        for cd in channel_densities_Ih:
            if "NonUniform" in cd.__class__.__name__:
                data_Ih = get_conductance_density_for_segments(cell, cd)
                self.assertNotIn(soma_group[0], data_Ih.keys())
                self.assertEqual(
                    len(data_Ih),
                    len(cell.get_all_segments_in_group("apical_dendrite_group")),
                )

    def test_plot_channel_densities(self):
        """Test the plot_channel_densities function."""
        cell_file = "tests/plot/L23-example/HL23PYR.cell.nml"
        cell: neuroml.Cell = read_neuroml2_file(cell_file).cells[0]

        # check with channel densities
        plot_channel_densities(
            cell,
            channel_density_ids=["Ih_apical", "Ih_somatic", "Ih_basal", "Ih"],
            distance_plots=True,
            show_plots_already=False,
            target_directory="tests/analysis",
        )
        plot_channel_densities(
            cell,
            ion_channels=["Ih"],
            distance_plots=True,
            show_plots_already=False,
            target_directory="tests/analysis",
        )


def _make_cell(cell_id: str = "test_cell", ca_pools: bool = False) -> neuroml.Cell:
    """Create a small three segment cell for channel density tests.

    Segment 0 is the soma, segments 1 and 2 form the dendrite.
    """
    cell_type = neuroml.Cell2CaPools if ca_pools else neuroml.Cell
    cell = cell_type(id=cell_id)
    cell.morphology = neuroml.Morphology(id=f"{cell_id}_morph")
    prox = neuroml.Point3DWithDiam(x=0, y=0, z=0, diameter=10)
    for i in range(3):
        seg = neuroml.Segment(
            id=i,
            name=f"seg_{i}",
            proximal=prox if i == 0 else None,
            distal=neuroml.Point3DWithDiam(x=10 * (i + 1), y=0, z=0, diameter=2),
            parent=neuroml.SegmentParent(segments=i - 1) if i > 0 else None,
        )
        cell.morphology.segments.append(seg)
    cell.morphology.segment_groups.append(
        neuroml.SegmentGroup(id="soma_group", members=[neuroml.Member(segments=0)])
    )
    cell.morphology.segment_groups.append(
        neuroml.SegmentGroup(
            id="dend_group",
            members=[neuroml.Member(segments=1), neuroml.Member(segments=2)],
        )
    )

    cds = [
        neuroml.ChannelDensity(
            id="na_soma",
            ion_channel="NaChan",
            cond_density="1200 S_per_m2",
            erev="50 mV",
            segment_groups="soma_group",
            ion="na",
        ),
        # zero on dendrite, non-zero on soma: min density is 0
        neuroml.ChannelDensity(
            id="k_soma",
            ion_channel="KChan",
            cond_density="360 S_per_m2",
            erev="-77 mV",
            segment_groups="soma_group",
            ion="k",
        ),
        neuroml.ChannelDensity(
            id="k_dend",
            ion_channel="KChan",
            cond_density="0 S_per_m2",
            erev="-77 mV",
            segment_groups="dend_group",
            ion="k",
        ),
        # on a single segment only
        neuroml.ChannelDensity(
            id="leak_seg2",
            ion_channel="LeakChan",
            cond_density="3 S_per_m2",
            erev="-54.3 mV",
            segments=2,
            ion="non_specific",
        ),
    ]
    vshift = neuroml.ChannelDensityVShift(
        id="ca_vshift",
        ion_channel="CaChan",
        cond_density="10 S_per_m2",
        erev="80 mV",
        segment_groups="soma_group",
        ion="ca",
        v_shift="5 mV",
    )
    ghk = neuroml.ChannelDensityGHK(
        id="ca_ghk",
        ion_channel="CaGHKChan",
        permeability="1e-8 m_per_s",
        segment_groups="soma_group",
        ion="ca",
    )
    if ca_pools:
        mp = neuroml.MembraneProperties2CaPools()
        cell.biophysical_properties2_ca_pools = neuroml.BiophysicalProperties2CaPools(
            id=f"{cell_id}_biophys", membrane_properties2_ca_pools=mp
        )
    else:
        mp = neuroml.MembraneProperties()
        cell.biophysical_properties = neuroml.BiophysicalProperties(
            id=f"{cell_id}_biophys", membrane_properties=mp
        )
    mp.channel_densities.extend(cds)
    mp.channel_density_v_shifts.append(vshift)
    mp.channel_density_ghks.append(ghk)
    mp.specific_capacitances.append(
        neuroml.SpecificCapacitance(value="1 uF_per_cm2", segment_groups="all")
    )
    return cell


def _write_doc(directory: str, cells: list) -> str:
    """Write cells to a NeuroML file in directory, return its path."""
    doc = neuroml.NeuroMLDocument(id="test_doc")
    for cell in cells:
        if isinstance(cell, neuroml.Cell2CaPools):
            doc.cell2_ca_poolses.append(cell)
        else:
            doc.cells.append(cell)
    path = os.path.join(directory, "test_cd.nml")
    neuroml.writers.NeuroMLWriter.write(doc, path)
    return path


class TestChannelDensityPlotsSmallCell(unittest.TestCase):
    """Tests using a small hand built cell"""

    def test_conductance_density_single_segment(self):
        """A density set on one segment is only reported for that segment."""
        cell = _make_cell()
        cd = get_channel_densities(cell)["LeakChan"][0]
        self.assertEqual(get_conductance_density_for_segments(cell, cd), {2: 3.0})
        # cached segment group lists must not be modified
        self.assertEqual(cell.get_all_segments_in_group("all"), [0, 1, 2])

    def test_conductance_density_seg_ids(self):
        """seg_ids may be ints or strings, and filter to where the density is."""
        cell = _make_cell()
        k_dend = get_channel_densities(cell)["KChan"][1]
        for seg_ids in [1, "1", [1], ["1", "0"]]:
            self.assertEqual(
                get_conductance_density_for_segments(cell, k_dend, seg_ids=seg_ids),
                {1: 0.0},
                msg=f"seg_ids={seg_ids!r}",
            )

    def test_get_channel_densities_ca_pools(self):
        """Densities are found on Cell2CaPools cells too."""
        cell = _make_cell(ca_pools=True)
        self.assertEqual(
            set(get_channel_densities(cell).keys()),
            {"NaChan", "KChan", "LeakChan", "CaChan", "CaGHKChan"},
        )

    def test_generate_channel_density_plots(self):
        """Check the SVG output and the returned info."""
        with tempfile.TemporaryDirectory() as tmpdir:
            nml_file = _write_doc(tmpdir, [_make_cell()])
            svg_files, info = generate_channel_density_plots(
                nml_file,
                text_densities=True,
                passives_erevs=True,
                target_directory=tmpdir,
            )
            self.assertEqual(len(svg_files), 1)
            self.assertEqual(
                os.path.basename(svg_files[0]), "test_cd.nml_channeldens.svg"
            )
            with open(svg_files[0]) as f:
                svg = f.read()

        # valid hex colours from get_ion_color, not "rgb(#,1,E)"
        self.assertNotIn("rgb(#", svg)
        self.assertIn("fill:#1E90FF", svg)  # na
        self.assertIn("fill:#CD5C5C", svg)  # k
        self.assertIn("fill:#8FBC8F", svg)  # ca (VShift density)

        cell_info = info["test_cell"]
        self.assertEqual(cell_info["KChan"], {"max": 360.0, "min": 0.0})
        self.assertEqual(cell_info["CaChan"], {"max": 10.0, "min": 10.0})
        # GHK densities use permeability and are not included
        self.assertNotIn("CaGHKChan", cell_info)
        self.assertAlmostEqual(cell_info["specific_capacitance_all"], 0.01)

    def test_generate_channel_density_plots_multiple_cells(self):
        """Each cell, including Cell2CaPools, gets its own SVG file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            nml_file = _write_doc(
                tmpdir, [_make_cell("cell_a"), _make_cell("cell_b", ca_pools=True)]
            )
            svg_files, info = generate_channel_density_plots(
                nml_file, passives_erevs=True, target_directory=tmpdir
            )
            self.assertEqual(
                sorted(os.path.basename(f) for f in svg_files),
                [
                    "test_cd.nml_cell_a_channeldens.svg",
                    "test_cd.nml_cell_b_channeldens.svg",
                ],
            )
            for f in svg_files:
                self.assertTrue(os.path.isfile(f))
        self.assertEqual(set(info.keys()), {"cell_a", "cell_b"})
        self.assertIn("specific_capacitance_all", info["cell_b"])

    def test_generate_channel_density_plots_non_uniform(self):
        """Non uniform densities are included, with a range of values."""
        with tempfile.TemporaryDirectory() as tmpdir:
            _, info = generate_channel_density_plots(
                "tests/plot/L23-example/HL23PYR.cell.nml", target_directory=tmpdir
            )
        ih = info["HL23PYR"]["Ih"]
        self.assertGreater(ih["max"], ih["min"])

    def test_plot_channel_densities_ymin_ymax(self):
        """ymin and ymax are passed on to the morphology plot."""
        cell = _make_cell()
        with mock.patch(
            "pyneuroml.analysis.ChannelDensityPlot.plot_2D_cell_morphology"
        ) as morph_plot:
            plot_channel_densities(
                cell,
                ion_channels="NaChan",
                ymin=1.0,
                ymax=2.0,
                show_plots_already=False,
            )
            plot_channel_densities(
                cell,
                channel_density_ids="na_soma",
                ymin=1.0,
                ymax=2.0,
                show_plots_already=False,
            )
        self.assertEqual(morph_plot.call_count, 2)
        for call in morph_plot.call_args_list:
            self.assertEqual(call.kwargs["datamin"], 1.0)
            self.assertEqual(call.kwargs["datamax"], 2.0)

    def test_generate_channel_density_plots_row_order(self):
        """Rows are grouped by ion, highest max density first within a group."""
        cell = _make_cell()
        mp = cell.biophysical_properties.membrane_properties
        for ion_channel, dens in [
            ("KChanLow", "10 S_per_m2"),
            ("KChanHigh", "1000 S_per_m2"),
        ]:
            mp.channel_densities.append(
                neuroml.ChannelDensity(
                    id=f"{ion_channel}_soma",
                    ion_channel=ion_channel,
                    cond_density=dens,
                    erev="-77 mV",
                    segment_groups="soma_group",
                    ion="k",
                )
            )
        with tempfile.TemporaryDirectory() as tmpdir:
            nml_file = _write_doc(tmpdir, [cell])
            svg_files, _ = generate_channel_density_plots(
                nml_file, target_directory=tmpdir
            )
            with open(svg_files[0]) as f:
                svg = f.read()

        # each bar is preceded by a "<!-- row ion_channel: ..." comment
        rows = re.findall(r"<!-- \d+ (\S+):", svg)
        self.assertEqual(
            rows, ["NaChan", "KChanHigh", "KChan", "KChanLow", "CaChan", "LeakChan"]
        )

    def test_generate_channel_density_plots_erevs(self):
        """Reversal potentials are listed per channel only when they differ."""
        cell = _make_cell()
        cell.biophysical_properties.membrane_properties.channel_densities.append(
            neuroml.ChannelDensity(
                id="nca_soma",
                ion_channel="NcaChan",
                cond_density="1 S_per_m2",
                erev="30 mV",
                segment_groups="soma_group",
                ion="non_specific",
            )
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            nml_file = _write_doc(tmpdir, [cell])
            svg_files, _ = generate_channel_density_plots(
                nml_file, passives_erevs=True, target_directory=tmpdir
            )
            with open(svg_files[0]) as f:
                svg = f.read()

        # one value for K (two channels): shown once, without channel names
        self.assertIn(">E K = -77 mV<", svg)
        # two values for non specific channels: shown per channel
        self.assertIn(">E pas = -54.3 mV (LeakChan)<", svg)
        self.assertIn(">E pas = 30 mV (NcaChan)<", svg)
