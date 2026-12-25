#!/usr/bin/env python3
"""Generate the integrator abstract and its outline evidence from the routed GDS."""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from klayout import db
from layout_common import GDS, INTERFACE_PINS, TOP
from route_nets import M1, M3

LAYOUT = Path(__file__).resolve().parent
SOCKET = "comparator.socket.json"
TOOLCHAIN_FIELDS = ("klt_version", "klt_git_commit", "klayout_version", "klt_reinstall_spec")


def klt(command, *args, gds=GDS):
    argv = ["klt", command, gds, "--top", TOP, "--format", "json", *args]
    return json.loads(subprocess.check_output(argv, cwd=LAYOUT))


def split_pin_metal(output: Path) -> None:
    """Give klt exact rectangles until klayout-tools#10897 preserves pin polygons."""
    layout = db.Layout()
    layout.read(GDS)
    for cell in layout.each_cell():
        for metal in (M1, M3):
            shapes = cell.shapes(layout.layer(*metal))
            drawn = db.Region(shapes)
            rectangles = drawn.decompose_trapezoids_to_region(db.Polygon.TD_htrapezoids)
            if any(not poly.is_box() for poly in rectangles.each()):
                raise ValueError(f"non-rectilinear pin metal in {cell.name} on {metal}")
            shapes.clear()
            shapes.insert(rectangles)
    layout.write(str(output))


def main():
    bbox = klt("stats")["bbox_um"]
    klt("socket-check", "--socket", SOCKET)
    with tempfile.TemporaryDirectory() as tmp:
        rect_gds = Path(tmp) / "rectangles.gds"
        split_pin_metal(rect_gds)
        lef = Path(tmp) / "comparator.lef"
        report = klt(
            "lef-abstract", "--socket", SOCKET, "--macro-name", TOP,
            "--pdk", "gf180mcuC", "--cell-library", "gf180mcu_fd_sc_mcu7t5v0",
            "--obs-mode", "detailed", "--require-power-pins", "--output", str(lef), gds=rect_gds,
        )
        # socket-check accepts a larger enclosing outline. The reservation must
        # match the actual cell, including the offset from its GDS origin.
        origin = {"x": bbox["left"], "y": bbox["bottom"]}
        size = {"width": bbox["width"], "height": bbox["height"]}
        if report.get("frame_shift_um") != origin or report["size_um"] != size:
            raise SystemExit("LEF frame or size differs from the routed GDS bounding box")
        if {pin["name"] for pin in report["pins"]} != set(INTERFACE_PINS):
            raise SystemExit("socket pin names differ from the comparator interface")
        for pin in report["pins"]:
            if pin["geometry_source"] != "drawn":
                raise SystemExit(f"{pin['name']} has no drawn LEF port at its socket position")
        provenance = report.get("provenance") or {}
        unreported = [field for field in TOOLCHAIN_FIELDS if not provenance.get(field)]
        if unreported:
            raise SystemExit(f"klt lef-abstract reported no {', '.join(unreported)} to stamp the toolchain")
        lef_bytes = lef.read_bytes()

    evidence = {
        "bbox_um": {edge: bbox[edge] for edge in ("left", "bottom", "right", "top")},
        "gds_sha256": hashlib.sha256(Path(GDS).read_bytes()).hexdigest(),
        "lef_sha256": hashlib.sha256(lef_bytes).hexdigest(),
        "toolchain": {field: provenance[field] for field in TOOLCHAIN_FIELDS},
    }
    (LAYOUT / "comparator.lef").write_bytes(lef_bytes)
    (LAYOUT / "comparator.abstract.json").write_text(json.dumps(evidence, indent=2) + "\n")


if __name__ == "__main__":
    main()
