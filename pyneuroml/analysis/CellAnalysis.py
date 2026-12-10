#!/usr/bin/env python3
"""
Generate a report on a NeuroML cell: a summary of the cell, the channel
densities on it, a plot of the range of conductance densities of each ion
channel, and plots of the kinetics (time courses, steady states and IV curves)
of each ion channel, generated with
:py:mod:`pyneuroml.analysis.NML2ChannelAnalysis`.

The report can be written to a Markdown file (with the figures saved in a
<cell id>_analysis_files folder next to it), or shown in a Jupyter notebook cell, e.g.:

.. code-block:: python

    from pyneuroml.analysis.CellAnalysis import CellAnalysis

    analysis = CellAnalysis("AWCon.cell.nml")
    analysis.show_report()                # show in the notebook
    analysis.write_markdown_report()      # write AWCon.cell.nml.md

On the command line, ``pynml-cellanalysis AWCon.cell.nml`` writes
AWCon.cell.nml.md (and the figures, in AWCon_analysis_files/) to the
directory containing AWCon.cell.nml, or to the directory given by ``-targetDirectory``.

File: pyneuroml/analysis/CellAnalysis.py

Copyright 2026 NeuroML contributors
"""

import argparse
import contextlib
import io
import logging
import os
import tempfile
import typing

import matplotlib.pyplot as plt

from pyneuroml import pynml
from pyneuroml.analysis import NML2ChannelAnalysis as nml2_channel_analysis
from pyneuroml.analysis.ChannelDensityPlot import (
    format_float,
    generate_channel_density_plots,
    get_channel_densities,
)
from pyneuroml.pynml import get_value_in_si
from pyneuroml.utils import get_ion_color
from pyneuroml.utils.cli import build_namespace

logger = logging.getLogger(__name__)

CELL_ANALYSIS_CLI_DEFAULTS = {
    "cellId": None,
    "targetDirectory": None,
    "temperature": nml2_channel_analysis.DEFAULTS["temperature"],
    "noChannelInfo": False,
}

# Voltage range (mV) for the channel info plots (voltage clamps & ramp):
# CLAMP_MIN_V to CLAMP_MAX_V in steps of CLAMP_STEP_V, starting at
# CLAMP_MIN_V_LOW_EREV instead if the reversal potential is <= -100 mV
CLAMP_MIN_V = -100
CLAMP_MIN_V_LOW_EREV = -120
CLAMP_MAX_V = 80
CLAMP_STEP_V = 5

# Channels with any gate time course (tau) at or above this (ms) get longer
# voltage clamps in the channel info plots
SLOW_TAU_MS = 20
# Only clamp potentials where the channel's current is at least this fraction
# of its largest current are used to find the max tau
CURRENT_THRESHOLD = 0.01
# Max time step (ms) for those longer simulations (NML2ChannelAnalysis scales
# the time step with the simulation duration)
MAX_SLOW_DT_MS = 0.01

# A report is a list of blocks: ("markdown", text) or ("image", file path)
ReportBlock = typing.Tuple[str, str]


def _in_notebook() -> bool:
    """Check if running in a Jupyter (IPython kernel) session."""
    try:
        from IPython import get_ipython
    except ImportError:
        return False
    shell = get_ipython()
    return shell is not None and "IPKernelApp" in shell.config


def _md_table(header: typing.List[str], rows: typing.List[typing.List[str]]) -> str:
    """Format a Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for row in rows:
        lines.append("| " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(lines)


def _si_to_str(value: typing.Optional[float], scale: float, units: str) -> str:
    """Format an SI value (or None) in the given units."""
    if value is None:
        return "-"
    return f"{format_float(value * scale)} {units}"


class CellAnalysis:
    """Generate a report on a NeuroML cell."""

    def print_(self, msg: str) -> None:
        print(f"CellAnalysis> {msg}")

    def __init__(
        self,
        nml_cell_file: str,
        cell_id: typing.Optional[str] = None,
        target_directory: typing.Optional[str] = None,
        temperature: float = nml2_channel_analysis.DEFAULTS["temperature"],
        include_channel_info: bool = True,
    ):
        """Load the cell.

        :param nml_cell_file: NeuroML file containing the cell
        :type nml_cell_file: str
        :param cell_id: id of the cell to analyse, required if the file
            contains more than one cell
        :type cell_id: str
        :param target_directory: directory to save the report in; figures are
            saved in the <cell id>_analysis_files folder inside it. If None,
            the directory containing nml_cell_file is used
        :type target_directory: str
        :param temperature: temperature (degC) at which to analyse the ion
            channel kinetics in the Channel info section
        :type temperature: float
        :param include_channel_info: include the Channel info section in the
            report. This runs a jNeuroML simulation for each ion channel, so
            can take some time
        :type include_channel_info: bool
        :raises ValueError: if no cell (or no cell with cell_id) is found, or
            if there are multiple cells and no cell_id is given
        """
        self.nml_cell_file = nml_cell_file
        if target_directory is None:
            target_directory = os.path.dirname(os.path.abspath(nml_cell_file))
        self.target_directory = target_directory
        self.temperature = temperature
        self.include_channel_info = include_channel_info
        self.nml_doc = pynml.read_neuroml2_file(nml_cell_file)

        cells = self.nml_doc.cells + self.nml_doc.cell2_ca_poolses
        self.print_(f"Loaded NeuroML file {nml_cell_file} with {len(cells)} cell(s)")

        if cell_id is None:
            if len(cells) == 0:
                raise ValueError(f"No cells found in {nml_cell_file}")
            if len(cells) > 1:
                raise ValueError(
                    f"Multiple cells found in {nml_cell_file}: please specify one of "
                    f"{[c.id for c in cells]}"
                )
            self.cell = cells[0]
        else:
            matching = [c for c in cells if c.id == cell_id]
            if len(matching) == 0:
                raise ValueError(f"No cell with id {cell_id} found in {nml_cell_file}")
            self.cell = matching[0]

    @property
    def figures_directory(self) -> str:
        """Directory the figures are saved in: <cell id>_analysis_files in the
        target directory."""
        return os.path.join(self.target_directory, f"{self.cell.id}_analysis_files")

    # Report contents

    def summary_blocks(self) -> typing.List[ReportBlock]:
        """Report blocks with a summary of the cell."""
        buffer = io.StringIO()
        try:
            self.cell.summary(string_buffer=buffer)
        except AttributeError as e:
            # libNeuroML's Cell.summary fails on cells without (for example)
            # intracellular properties, after writing the rest of the summary
            logger.warning(f"Summary of cell {self.cell.id} may be incomplete: {e}")
        return [
            ("markdown", "## Summary"),
            ("markdown", f"```\n{buffer.getvalue().strip()}\n```"),
        ]

    def channel_blocks(self) -> typing.List[ReportBlock]:
        """Report blocks with the channel density plot and tables.

        Generates the channel density SVG in the figures directory.
        """
        os.makedirs(self.figures_directory, exist_ok=True)
        # generate_channel_density_plots prints the SVG contents: hide this
        with contextlib.redirect_stdout(io.StringIO()):
            svg_files, all_info = generate_channel_density_plots(
                self.nml_cell_file,
                text_densities=True,
                passives_erevs=True,
                target_directory=self.figures_directory,
            )
        # one file is generated per cell: when there are several cells, the
        # file names include the cell id
        if len(svg_files) > 1:
            svg_files = [f for f in svg_files if f"_{self.cell.id}_channeldens" in f]
        self.channel_info = all_info.get(self.cell.id, {})

        blocks: typing.List[ReportBlock] = [("markdown", "## Channel densities")]
        for svg_file in svg_files:
            blocks.append(("image", svg_file))

        # tables: shown in a collapsed <details> section under the plot
        table_blocks: typing.List[ReportBlock] = []

        # all channel densities on the cell
        rows = []
        for ion_channel, cds in get_channel_densities(self.cell).items():
            for cd in cds:
                if getattr(cd, "cond_density", None) is not None:
                    density = cd.cond_density
                elif getattr(cd, "permeability", None) is not None:
                    density = f"{cd.permeability} (permeability)"
                else:
                    density = "non uniform"
                if getattr(cd, "segments", None) is not None:
                    location = f"segment {cd.segments}"
                elif getattr(cd, "segment_groups", None) is not None:
                    location = cd.segment_groups
                else:
                    location = ", ".join(
                        vp.segment_groups for vp in cd.variable_parameters
                    )
                rows.append(
                    [
                        cd.id,
                        ion_channel,
                        cd.ion,
                        cd.__class__.__name__,
                        density,
                        getattr(cd, "erev", None) or "-",
                        location,
                    ]
                )
        table_blocks.append(
            (
                "markdown",
                _md_table(
                    [
                        "Id",
                        "Ion channel",
                        "Ion",
                        "Type",
                        "Conductance density",
                        "Reversal potential",
                        "Segment group",
                    ],
                    rows,
                ),
            )
        )

        # range of conductance densities per ion channel
        ranges = [
            [
                ion_channel,
                _si_to_str(value["min"], 1, "S/m²"),
                _si_to_str(value["max"], 1, "S/m²"),
            ]
            for ion_channel, value in self.channel_info.items()
            if isinstance(value, dict)
        ]
        if ranges:
            table_blocks.append(("markdown", "### Conductance density ranges"))
            table_blocks.append(
                ("markdown", _md_table(["Ion channel", "Min", "Max"], ranges))
            )

        # reversal potentials and specific capacitances
        passives = []
        for key, name in [
            ("ena", "E Na"),
            ("ek", "E K"),
            ("eca", "E Ca"),
            ("eh", "E H"),
            ("epas", "E pas"),
        ]:
            if self.channel_info.get(key) is not None:
                passives.append([name, _si_to_str(self.channel_info[key], 1e3, "mV")])
        for key, value in self.channel_info.items():
            if key.startswith("specific_capacitance_"):
                group = key[len("specific_capacitance_") :]
                passives.append([f"C ({group})", _si_to_str(value, 1e2, "µF/cm²")])
        if passives:
            table_blocks.append(
                ("markdown", "### Reversal potentials and capacitances")
            )
            table_blocks.append(
                ("markdown", _md_table(["Property", "Value"], passives))
            )

        # a single block, so the <details> element is not split when displayed
        # in a notebook. It is collapsed until clicked.
        tables_md = "\n\n".join(content for _, content in table_blocks)
        blocks.append(
            (
                "markdown",
                f"<details>\n<summary>More info</summary>\n\n{tables_md}\n\n</details>",
            )
        )

        return blocks

    def _find_ion_channels(self) -> typing.Dict[str, typing.Any]:
        """Find the definitions of ion channels included by the cell file.

        :returns: dictionary of ion channel id: ion channel object, with the
            file it was loaded from set as its "file" attribute
        """
        base_dir = os.path.dirname(os.path.abspath(self.nml_cell_file))
        candidate_files = [
            os.path.join(base_dir, inc.href) for inc in self.nml_doc.includes
        ]
        # channels may also be defined in the cell file itself
        candidate_files.append(os.path.abspath(self.nml_cell_file))

        channels = {}  # type: typing.Dict[str, typing.Any]
        for channel_file in candidate_files:
            if not os.path.isfile(channel_file):
                continue
            try:
                found = nml2_channel_analysis.get_channels_from_channel_file(
                    channel_file
                )
            except ValueError:
                # no channels in this file
                continue
            for channel in found:
                # first definition found wins: includes before the cell file
                channels.setdefault(channel.id, channel)
        return channels

    @staticmethod
    def _run_channel_simulations(
        channel: typing.Any, a: typing.Any
    ) -> typing.Dict[str, typing.Any]:
        """Generate the NML2ChannelAnalysis LEMS file for a channel and run it
        in jNeuroML (in the current OUTPUT_DIR/working directory).

        :returns: results of the simulation
        """
        lems_file = nml2_channel_analysis.make_lems_file(channel, a)
        results = pynml.run_lems_with_jneuroml(
            lems_file,
            nogui=True,
            load_saved_data=True,
            plot=False,
            verbose=False,
            exit_on_fail=False,
        )
        if not results:
            raise RuntimeError(f"jNeuroML failed to run {lems_file}")
        return results

    @staticmethod
    def _max_tau_ms(
        channel: typing.Any,
        results: typing.Dict[str, typing.Any],
        iv_data: typing.Dict[str, typing.Any],
    ) -> float:
        """Largest time course (ms) of any gate of the channel, at the
        clamp potentials where the channel passes a significant current.

        A clamp potential is used if the peak or steady state current there
        is at least CURRENT_THRESHOLD of the largest (peak or steady state)
        current at any clamp potential. A very slow gate at potentials where
        the channel passes (almost) no current, e.g. recovery from
        inactivation at hyperpolarised potentials, has no visible effect on
        the currents in the voltage clamps.

        :param results: results of the NML2ChannelAnalysis simulation
        :param iv_data: IV curve data computed from these results, from
            :py:func:`pyneuroml.analysis.NML2ChannelAnalysis.compute_iv_curve`
        """
        prefix = f"rampCellPop0[0]/test/{channel.id}"
        ramp_v = results[nml2_channel_analysis.V]
        hold_v = iv_data["hold_v"]

        current = {
            v: max(abs(iv_data["i_peak"][v]), abs(iv_data["i_steady"][v] or 0))
            for v in hold_v
        }
        max_current = max(current.values(), default=0)
        if max_current > 0:
            clamp_vs = [
                v for v in hold_v if current[v] >= CURRENT_THRESHOLD * max_current
            ]
        else:
            clamp_vs = list(hold_v)

        # points on the voltage ramp nearest the clamp potentials
        indices = [
            min(range(len(ramp_v)), key=lambda i: abs(ramp_v[i] - v))
            for v in clamp_vs
        ]

        max_tau = 0.0
        for g in nml2_channel_analysis.get_channel_gates(channel):
            taus = results.get(f"{prefix}/{g}/tau", [])
            for i in indices:
                if i < len(taus):
                    max_tau = max(max_tau, taus[i] * 1000)
        return max_tau

    @staticmethod
    def _clamp_timings(max_tau_ms: float) -> typing.Dict[str, float]:
        """Voltage clamp timings for a slow channel: a clamp duration of
        about 4 times the max tau (rounded to the nearest 100 ms), with the
        same 10%/80%/10% (off/on/off) split as the defaults. The time step
        is kept at or below MAX_SLOW_DT_MS."""
        clamp_duration = max(100, round(4 * max_tau_ms / 100) * 100)
        duration = clamp_duration * 10 / 8
        # NML2ChannelAnalysis uses dt = 0.000025 * duration * scaleDt
        default_dt = 0.000025 * duration
        return {
            "clampDuration": clamp_duration,
            "clampDelay": clamp_duration / 8,
            "duration": duration,
            "scaleDt": min(1, MAX_SLOW_DT_MS / default_dt),
        }

    def _analyse_channel(
        self, channel: typing.Any, erev_mv: float, ion: str, run_dir: str
    ) -> typing.List[str]:
        """Run the NML2ChannelAnalysis simulations for a channel, and save a
        2x2 grid of plots of its time course(s) and steady state(s) (top row)
        and its currents at clamped potentials and IV curves (bottom row).

        :param channel: ion channel object, with a "file" attribute
        :param erev_mv: reversal potential (mV) to use for the IV curves
        :param ion: ion of the channel, for the colour of the reversal
            potential line on the IV curves
        :param run_dir: directory to generate and run the LEMS files in
        :returns: list of figure files (one, with the grid of plots)
        """
        def channel_analysis_args(**kwargs):
            return build_namespace(
                nml2_channel_analysis.DEFAULTS,
                temperature=self.temperature,
                erev=erev_mv,
                ivCurve=True,
                minV=CLAMP_MIN_V_LOW_EREV if erev_mv <= -100 else CLAMP_MIN_V,
                maxV=CLAMP_MAX_V,
                stepTargetVoltage=CLAMP_STEP_V,
                **kwargs,
            )

        a = channel_analysis_args()
        figures = []
        # NML2ChannelAnalysis writes its LEMS files to OUTPUT_DIR and some
        # data files to the working directory: keep both in run_dir
        old_output_dir = nml2_channel_analysis.OUTPUT_DIR
        old_cwd = os.getcwd()
        try:
            nml2_channel_analysis.OUTPUT_DIR = run_dir
            os.chdir(run_dir)
            results = self._run_channel_simulations(channel, a)
            iv_data = nml2_channel_analysis.compute_iv_curve(channel, a, results)

            # for slow channels (where they pass current), lengthen the
            # voltage clamp so the currents can (nearly) reach steady state
            max_tau = self._max_tau_ms(channel, results, iv_data)
            if max_tau >= SLOW_TAU_MS:
                timings = self._clamp_timings(max_tau)
                self.print_(
                    f"  Max tau of {channel.id}: {max_tau:.1f} ms; using clamp "
                    f"delay/duration {timings['clampDelay']}/"
                    f"{timings['clampDuration']} ms"
                )
                a = channel_analysis_args(**timings)
                results = self._run_channel_simulations(channel, a)
                iv_data = nml2_channel_analysis.compute_iv_curve(channel, a, results)

            # 2x2 grid: time course & steady state on top, clamp currents &
            # IV curves below
            fig, axes = plt.subplots(2, 2, figsize=(12, 9))
            nml2_channel_analysis.plot_kinetics(channel, a, results, ax=axes[0, 0])
            axes[0, 0].set_title("Time course(s)")
            nml2_channel_analysis.plot_steady_state(
                channel, a, results, ax=axes[0, 1]
            )
            axes[0, 1].set_title("Steady state(s)")
            nml2_channel_analysis.plot_iv_curve_vm(
                channel,
                a,
                iv_data["hold_v"],
                iv_data["times"],
                iv_data["currents"],
                ax=axes[1, 0],
                linewidth=0.6,
            )
            axes[1, 0].set_title("Currents at clamped potentials")
            nml2_channel_analysis.plot_iv_curve(
                a,
                iv_data["hold_v"],
                iv_data["i_peak"],
                "ko-",
                label="Peak currents",
                markersize=3,
                linewidth=1,
                ax=axes[1, 1],
            )
            nml2_channel_analysis.plot_iv_curve(
                a,
                iv_data["hold_v"],
                iv_data["i_steady"],
                "ro-",
                same_fig=True,
                label="Steady state currents",
                markersize=3,
                linewidth=1,
                ax=axes[1, 1],
            )
            axes[1, 1].axvline(
                erev_mv,
                color=get_ion_color(ion),
                linestyle="--",
                label=f"E {ion} = {erev_mv} mV",
            )
            axes[1, 1].legend(loc=2)
            axes[1, 1].set_title("IV curves")

            fig.suptitle(
                f"{channel.id} at {self.temperature} degC (erev for IV: {erev_mv} mV)"
            )
            fig.tight_layout()
            path = os.path.join(
                os.path.abspath(self.figures_directory), f"{channel.id}.png"
            )
            fig.savefig(path, bbox_inches="tight")
            figures.append(path)
        finally:
            nml2_channel_analysis.OUTPUT_DIR = old_output_dir
            os.chdir(old_cwd)
            # don't leave figures open (they would be shown by notebooks)
            plt.close("all")
        return figures

    def channel_info_blocks(self) -> typing.List[ReportBlock]:
        """Report blocks with information on each ion channel on the cell: its
        definition, and plots of its time course(s), steady state(s) and IV
        curves.

        Runs a jNeuroML simulation for each ion channel (using
        :py:mod:`pyneuroml.analysis.NML2ChannelAnalysis`), and saves the plots
        in the figures directory.
        """
        os.makedirs(self.figures_directory, exist_ok=True)
        channel_densities = get_channel_densities(self.cell)
        definitions = self._find_ion_channels()

        # order channels by ion, as in the channel density plot
        ion_order = {"na": 0, "k": 1, "ca": 2}
        ion_channels = sorted(
            channel_densities.keys(),
            key=lambda ch: ion_order.get(channel_densities[ch][0].ion, 3),
        )

        blocks: typing.List[ReportBlock] = [
            ("markdown", "## Channel info"),
            (
                "markdown",
                f"Ion channel kinetics at T = {self.temperature} degC, "
                f"[Ca2+] = {nml2_channel_analysis.DEFAULTS['caConc']} mM. "
                "IV curves use the reversal potential of the channel on this "
                "cell (0 mV if none is set, e.g. for Nernst channel densities).",
            ),
        ]

        with tempfile.TemporaryDirectory() as run_dir:
            for ion_channel in ion_channels:
                cds = channel_densities[ion_channel]
                blocks.append(("markdown", f"### {ion_channel}"))

                channel = definitions.get(ion_channel)
                if channel is None:
                    blocks.append(
                        (
                            "markdown",
                            "Definition of this ion channel not found in the "
                            "files included by the cell file.",
                        )
                    )
                    continue

                details = [
                    f"**Ion:** {cds[0].ion}",
                    f"**Defined in:** `{os.path.basename(channel.file)}`",
                    "**Conductance:** "
                    + nml2_channel_analysis.get_conductance_expression(channel),
                ]
                if channel.notes:
                    details.append(f"**Notes:** {channel.notes.strip()}")
                blocks.append(("markdown", "  \n".join(details)))

                if len(nml2_channel_analysis.get_channel_gates(channel)) == 0:
                    blocks.append(
                        (
                            "markdown",
                            "Passive channel (no gates): no kinetics to plot.",
                        )
                    )
                    continue

                erevs = [
                    get_value_in_si(cd.erev)
                    for cd in cds
                    if getattr(cd, "erev", None) is not None
                ]
                erev_mv = float(format_float(erevs[0] * 1000)) if erevs else 0.0

                self.print_(f"Analysing ion channel {ion_channel}")
                try:
                    figures = self._analyse_channel(
                        channel, erev_mv, cds[0].ion, run_dir
                    )
                except Exception as e:
                    logger.warning(f"Could not analyse ion channel {ion_channel}: {e}")
                    blocks.append(
                        ("markdown", f"Could not analyse this ion channel: {e}")
                    )
                    continue
                for figure in figures:
                    blocks.append(("image", figure))

        return blocks

    def report_blocks(self) -> typing.List[ReportBlock]:
        """All blocks of the report."""
        return (
            [
                ("markdown", f"# Cell: {self.cell.id}"),
                (
                    "markdown",
                    f"Analysis of cell `{self.cell.id}` in "
                    f"`{os.path.basename(self.nml_cell_file)}`",
                ),
            ]
            + self.summary_blocks()
            + self.channel_blocks()
            + (self.channel_info_blocks() if self.include_channel_info else [])
        )

    # Output

    @staticmethod
    def _display(blocks: typing.List[ReportBlock]) -> None:
        """Show blocks in a notebook, or print them otherwise."""
        if _in_notebook():
            from IPython.display import SVG, Image, Markdown, display

            for kind, content in blocks:
                if kind == "image":
                    if content.endswith(".svg"):
                        display(SVG(filename=content))
                    else:
                        display(Image(filename=content))
                else:
                    display(Markdown(content))
        else:
            for kind, content in blocks:
                if kind == "image":
                    print(f"Image: {os.path.abspath(content)}\n")
                else:
                    print(content + "\n")

    def show_report(self) -> None:
        """Show the full report in a notebook cell (or print it otherwise)."""
        self._display(self.report_blocks())

    def print_info(self) -> None:
        """Show the summary of the cell."""
        self._display(self.summary_blocks())

    def channel_analysis(self) -> typing.Dict[str, typing.Any]:
        """Show the channel density plot and tables.

        :returns: dictionary of information on the channel densities of the
            cell, as generated by
            :py:func:`pyneuroml.analysis.ChannelDensityPlot.generate_channel_density_plots`
        """
        self._display(self.channel_blocks())
        return self.channel_info

    def write_markdown_report(self, md_file: typing.Optional[str] = None) -> str:
        """Write the full report to a Markdown file.

        Figures are saved in the figures directory (<cell id>_analysis_files
        in the target directory), and linked to from the Markdown file with
        relative paths.

        :param md_file: path of the Markdown file to write. If None,
            <target directory>/<NeuroML file name>.md is used
        :type md_file: str
        :returns: path of the Markdown file written
        """
        if md_file is None:
            md_file = os.path.join(
                self.target_directory, os.path.basename(self.nml_cell_file) + ".md"
            )
        md_dir = os.path.dirname(os.path.abspath(md_file))
        os.makedirs(md_dir, exist_ok=True)

        parts = []
        for kind, content in self.report_blocks():
            if kind == "image":
                rel_path = os.path.relpath(os.path.abspath(content), md_dir)
                parts.append(f"![{os.path.basename(content)}]({rel_path})")
            else:
                parts.append(content)

        with open(md_file, "w", encoding="utf-8") as f:
            f.write("\n\n".join(parts) + "\n")
        self.print_(f"Written report to {os.path.abspath(md_file)}")
        return md_file


def cell_analysis_process_args():
    """Parse command-line arguments.

    :returns: parsed arguments
    """
    parser = argparse.ArgumentParser(
        description=(
            "Generate a Markdown report on a NeuroML cell (<file>.md), with "
            "summary information, its channel densities, a channel density plot, "
            "and plots of the kinetics of each ion channel"
        )
    )

    parser.add_argument(
        "nmlFile",
        type=str,
        metavar="<NeuroML 2 file>",
        help="Name of the NeuroML 2 file containing the cell",
    )
    parser.add_argument(
        "-cellId",
        type=str,
        metavar="<cell id>",
        default=CELL_ANALYSIS_CLI_DEFAULTS["cellId"],
        help="Id of the cell to analyse (required if the file has more than one cell)",
    )
    parser.add_argument(
        "-targetDirectory",
        type=str,
        metavar="<directory>",
        default=CELL_ANALYSIS_CLI_DEFAULTS["targetDirectory"],
        help=(
            "Directory to save the Markdown report and figures in "
            "(default: the directory containing the NeuroML file)"
        ),
    )

    parser.add_argument(
        "-temperature",
        type=float,
        metavar="<temperature>",
        default=CELL_ANALYSIS_CLI_DEFAULTS["temperature"],
        help="Temperature (degC) at which to analyse the ion channel kinetics",
    )
    parser.add_argument(
        "-noChannelInfo",
        action="store_true",
        default=CELL_ANALYSIS_CLI_DEFAULTS["noChannelInfo"],
        help=(
            "Do not include the Channel info section (time courses, steady "
            "states and IV curves of each ion channel), which needs a jNeuroML "
            "simulation per channel"
        ),
    )

    return parser.parse_args()


def cell_analysis_runner(a=None, **kwargs) -> str:
    """Run the cell analysis for the given arguments.

    :returns: path of the Markdown report written
    """
    a = build_namespace(CELL_ANALYSIS_CLI_DEFAULTS, a, **kwargs)
    analysis = CellAnalysis(
        a.nml_file,
        cell_id=a.cell_id,
        target_directory=a.target_directory,
        temperature=a.temperature,
        include_channel_info=not a.no_channel_info,
    )
    return analysis.write_markdown_report()


def main(args=None) -> None:
    """Main runner method for pynml-cellanalysis."""
    if args is None:
        args = cell_analysis_process_args()
    cell_analysis_runner(a=args)


if __name__ == "__main__":
    main()
