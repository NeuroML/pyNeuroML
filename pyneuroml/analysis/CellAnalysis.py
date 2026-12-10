#!/usr/bin/env python3
"""
Generate a report on a NeuroML cell: a summary of the cell, the channel
densities on it, and a plot of the range of conductance densities of each ion
channel.

The report can be written to a Markdown file (with the figures saved alongside
it), or shown in a Jupyter notebook cell, e.g.:

.. code-block:: python

    from pyneuroml.analysis.CellAnalysis import CellAnalysis

    analysis = CellAnalysis("AWCon.cell.nml")
    analysis.show_report()                # show in the notebook
    analysis.write_markdown_report()      # write AWCon.cell.nml.md

On the command line, ``pynml-cellanalysis AWCon.cell.nml`` writes
AWCon.cell.nml.md (and the figures) to the current directory, or to the
directory given by ``-targetDirectory``.

File: pyneuroml/analysis/CellAnalysis.py

Copyright 2026 NeuroML contributors
"""

import argparse
import contextlib
import io
import logging
import os
import typing

from pyneuroml import pynml
from pyneuroml.analysis.ChannelDensityPlot import (
    format_float,
    generate_channel_density_plots,
    get_channel_densities,
)
from pyneuroml.utils.cli import build_namespace

logger = logging.getLogger(__name__)

CELL_ANALYSIS_CLI_DEFAULTS = {
    "cellId": None,
    "targetDirectory": ".",
}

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
        target_directory: str = ".",
    ):
        """Load the cell.

        :param nml_cell_file: NeuroML file containing the cell
        :type nml_cell_file: str
        :param cell_id: id of the cell to analyse, required if the file
            contains more than one cell
        :type cell_id: str
        :param target_directory: directory to save the report and figures in
        :type target_directory: str
        :raises ValueError: if no cell (or no cell with cell_id) is found, or
            if there are multiple cells and no cell_id is given
        """
        self.nml_cell_file = nml_cell_file
        self.target_directory = target_directory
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

    # Report contents

    def summary_blocks(self) -> typing.List[ReportBlock]:
        """Report blocks with a summary of the cell."""
        buffer = io.StringIO()
        self.cell.summary(string_buffer=buffer)
        return [
            ("markdown", "## Summary"),
            ("markdown", f"```\n{buffer.getvalue().strip()}\n```"),
        ]

    def channel_blocks(self) -> typing.List[ReportBlock]:
        """Report blocks with the channel density plot and tables.

        Generates the channel density SVG in the target directory.
        """
        os.makedirs(self.target_directory, exist_ok=True)
        # generate_channel_density_plots prints the SVG contents: hide this
        with contextlib.redirect_stdout(io.StringIO()):
            svg_files, all_info = generate_channel_density_plots(
                self.nml_cell_file,
                text_densities=True,
                passives_erevs=True,
                target_directory=self.target_directory,
            )
        # one file is generated per cell: when there are several cells, the
        # file names include the cell id
        if len(svg_files) > 1:
            svg_files = [f for f in svg_files if f"_{self.cell.id}_channeldens" in f]
        self.channel_info = all_info.get(self.cell.id, {})

        blocks: typing.List[ReportBlock] = [("markdown", "## Channel densities")]
        for svg_file in svg_files:
            blocks.append(("image", svg_file))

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
        blocks.append(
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
            blocks.append(("markdown", "### Conductance density ranges"))
            blocks.append(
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
            blocks.append(("markdown", "### Reversal potentials and capacitances"))
            blocks.append(("markdown", _md_table(["Property", "Value"], passives)))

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

        Figures are saved in the target directory, and linked to from the
        Markdown file with relative paths.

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
            "summary information, its channel densities, and a channel density plot"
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
        help="Directory to save the Markdown report and figures in",
    )

    return parser.parse_args()


def cell_analysis_runner(a=None, **kwargs) -> str:
    """Run the cell analysis for the given arguments.

    :returns: path of the Markdown report written
    """
    a = build_namespace(CELL_ANALYSIS_CLI_DEFAULTS, a, **kwargs)
    analysis = CellAnalysis(
        a.nml_file, cell_id=a.cell_id, target_directory=a.target_directory
    )
    return analysis.write_markdown_report()


def main(args=None) -> None:
    """Main runner method for pynml-cellanalysis."""
    if args is None:
        args = cell_analysis_process_args()
    cell_analysis_runner(a=args)


if __name__ == "__main__":
    main()
