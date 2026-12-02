"""Parse and edit the extracted comparator's SPICE star-model parasitics."""

from __future__ import annotations

import math
import re

#: Schematic device-geometry convention (design/comparator.spice, nf=1).
SCH_DIFF_LEN_UM = 0.18

#: `vsubs-tied`: the tie resistance replacing the extraction's 1e12 ohm.
VSUBS_TIE_OHM = "1e-3"

# --------------------------------------------------------------------------- #
# Netlist parsing
# --------------------------------------------------------------------------- #

_LEG_RE = re.compile(r"^R(?P<net>\S+)_t(?P<k>\d+) (?P=net)__t(?P=k) (?P=net) (?P<val>\S+)$")
_CG_RE = re.compile(r"^C(?P<net>\S+) (?P=net) vsubs (?P<val>\S+)$")
_CC_RE = re.compile(r"^Ccc_(?P<a>\S+?)_(?P<b>\S+) (?P=a) (?P=b) (?P<val>\S+)$")
_TIE_RE = re.compile(r"^Rvsubs_dctie vsubs 0 (?P<val>\S+)$")
_MOS_RE = re.compile(r"^M\S+ ")
_SI = {"T": 1e12, "G": 1e9, "MEG": 1e6, "K": 1e3, "M": 1e-3, "U": 1e-6,
       "N": 1e-9, "P": 1e-12, "F": 1e-15}


def si(text: str) -> float:
    m = re.fullmatch(r"([-+0-9.eE]+?)(MEG|[TGKMUNPF])?", text.strip(), re.IGNORECASE)
    if not m:
        raise ValueError(f"not a SPICE number: {text!r}")
    return float(m.group(1)) * (_SI[m.group(2).upper()] if m.group(2) else 1.0)


def parse(text: str) -> dict:
    """The parasitic cards of an extracted netlist, by shape. Raises on a
    netlist with no parasitic cards (nothing to attribute)."""
    legs: dict[str, list[tuple[int, float]]] = {}
    cg: dict[str, float] = {}
    cc: list[tuple[str, str, float]] = []
    tie = None
    for line in text.splitlines():
        if m := _LEG_RE.match(line):
            legs.setdefault(m["net"], []).append((int(m["k"]), si(m["val"])))
        elif m := _CC_RE.match(line):
            cc.append((m["a"], m["b"], si(m["val"])))
        elif m := _CG_RE.match(line):
            cg[m["net"]] = si(m["val"])
        elif m := _TIE_RE.match(line):
            tie = si(m["val"])
    if not legs or not cg:
        raise ValueError("no star-model parasitic cards found")
    nets = sorted(set(legs) | set(cg))
    return {"nets": nets, "legs": legs, "cg": cg, "cc": cc, "vsubs_tie_ohm": tie}


def net_summary(p: dict) -> dict[str, dict]:
    """Per-net totals: leg count, sum and parallel-equivalent of the star
    legs, ground C, and the coupling C touching the net."""
    out = {}
    for n in p["nets"]:
        legs = [v for _, v in p["legs"].get(n, [])]
        cc = sum(v for a, b, v in p["cc"] if n in (a, b))
        out[n] = {
            "legs": len(legs),
            "r_sum_ohm": sum(legs),
            "r_max_leg_ohm": max(legs) if legs else 0.0,
            "c_ground_ff": p["cg"].get(n, 0.0) * 1e15,
            "c_coupling_ff": cc * 1e15,
        }
    return out


# --------------------------------------------------------------------------- #
# Netlist edits (each one a pure text transform of the cited netlist)
# --------------------------------------------------------------------------- #

def join_continuations(text: str) -> list[str]:
    out: list[str] = []
    for line in text.splitlines():
        if line.startswith("+") and out:
            out[-1] = out[-1] + " " + line[1:].strip()
        else:
            out.append(line)
    return out


def drop_r(text: str, nets: set[str]) -> str:
    """Remove the series R of `nets`: drop each leg card and merge the leg's
    terminal node `<net>__t<k>` into the hub `<net>` everywhere else."""
    term = re.compile(r"^(?P<net>.+)__t\d+$")
    out = []
    for line in text.splitlines():
        m = _LEG_RE.match(line)
        if m and m["net"] in nets:
            continue
        if line.startswith(("*", ".")) or not line.strip():
            out.append(line)
            continue
        toks = line.split(" ")
        for i, tok in enumerate(toks):
            t = term.match(tok)
            if t and t["net"] in nets:
                toks[i] = t["net"]
        out.append(" ".join(toks))
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def drop_cg(text: str, nets: set[str]) -> str:
    keep = []
    for line in text.splitlines():
        m = _CG_RE.match(line)
        if m and m["net"] in nets:
            continue
        keep.append(line)
    return "\n".join(keep) + ("\n" if text.endswith("\n") else "")


def drop_cc(text: str) -> str:
    keep = [l for l in text.splitlines() if not _CC_RE.match(l)]
    return "\n".join(keep) + ("\n" if text.endswith("\n") else "")


def tie_vsubs(text: str) -> str:
    out, n = [], 0
    for line in text.splitlines():
        if _TIE_RE.match(line):
            line = f"Rvsubs_dctie vsubs 0 {VSUBS_TIE_OHM}"
            n += 1
        out.append(line)
    if n != 1:
        raise ValueError(f"expected exactly one vsubs tie card, found {n}")
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def schematic_device_geometry(text: str) -> str:
    """Rewrite every MOSFET card's junction geometry to the schematic's
    convention (nf=1). Only AS/AD/PS/PD are replaced; NRS/NRD/SA/SB/SD are
    appended, as the schematic passes them."""
    out, n = [], 0
    d = SCH_DIFF_LEN_UM
    for line in join_continuations(text):
        if _MOS_RE.match(line):
            w_um = si(re.search(r"\bW=(\S+)", line).group(1)) * 1e6
            line = re.sub(r"\s(AS|AD|PS|PD)=\S+", "", line)
            line += (f" AS={w_um * d:.6g}P AD={w_um * d:.6g}P"
                     f" PS={2 * (w_um + d):.6g}U PD={2 * (w_um + d):.6g}U"
                     f" NRS={d / w_um:.6g} NRD={d / w_um:.6g} SA=0 SB=0 SD=0")
            n += 1
        out.append(line)
    if n == 0:
        raise ValueError("no MOSFET cards to rewrite")
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def validate_factor(f, what: str, *, low: float = 0.0, low_inclusive: bool = False,
                    high=None) -> float:
    """A finite real number above `low` (or at it, if `low_inclusive`) and, if
    `high` is given, at most `high`. bool and non-numbers are refused."""
    if isinstance(f, bool) or not isinstance(f, (int, float)):
        raise ValueError(f"{what} factor must be a real number, got {f!r}")
    f = float(f)
    ok = math.isfinite(f) and (f >= low if low_inclusive else f > low) \
        and (high is None or f <= high)
    if not ok:
        if high is None:
            rng = "positive" if low == 0.0 and not low_inclusive else f"above {low}"
            raise ValueError(f"{what} factor must be finite and {rng}, got {f!r}")
        lb, rb = ("[" if low_inclusive else "("), "]"
        raise ValueError(f"{what} factor must be finite and within "
                         f"{lb}{low:g}, {high:g}{rb}, got {f!r}")
    return f


def validate_fraction(f) -> float:
    """A retained-C factor must be a finite real number in [0, 1]. Anything
    else (negative, >1, NaN, inf, bool, non-number) is refused: this study is
    a bounded reduction sweep, never an increase and never an extrapolation."""
    return validate_factor(f, "retained-C", low=0.0, low_inclusive=True, high=1.0)


def scale_cg(text: str, nets, factor) -> str:
    """Multiply the ground-C card of each net in `nets` by `factor`; touch
    nothing else. factor == 1.0 returns `text` unchanged (byte-identical);
    factor == 0.0 drops the cards exactly like `drop_cg` (the #229 endpoint)."""
    factor = validate_fraction(factor)
    nets = set(nets)
    if not nets:
        raise ValueError("no nets to scale")
    have = set(parse(text)["cg"])
    unknown = sorted(nets - have)
    if unknown:
        raise ValueError(f"nets with no ground-C card: {unknown}")
    if factor == 1.0:
        return text
    if factor == 0.0:
        return drop_cg(text, nets)
    out = []
    for line in text.splitlines():
        m = _CG_RE.match(line)
        if m and m["net"] in nets:
            line = f"C{m['net']} {m['net']} vsubs {si(m['val']) * factor:.9g}"
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def retained_ff(text: str, nets) -> dict[str, float]:
    """Actual per-net ground C (fF) present in a variant netlist."""
    cg = parse(text)["cg"]
    return {n: cg.get(n, 0.0) * 1e15 for n in nets}


def validate_positive_fraction(f, what: str = "retained") -> float:
    """A combined-study factor: a finite real number in (0, 1]. Zero is
    refused (positive retained C and R is a requirement of #264), as are
    negative, >1, NaN, inf, bool and non-numbers."""
    return validate_factor(f, what, low=0.0, high=1.0)


def scale_r(text: str, nets, factor) -> str:
    """Multiply every series-R leg card of each net in `nets` by `factor`;
    touch nothing else (the `Rvsubs_dctie` tie is not a leg card). factor ==
    1.0 returns `text` unchanged (the same object)."""
    factor = validate_positive_fraction(factor, "series-R")
    nets = set(nets)
    if not nets:
        raise ValueError("no nets to scale")
    unknown = sorted(nets - set(parse(text)["legs"]))
    if unknown:
        raise ValueError(f"nets with no series-R leg card: {unknown}")
    if factor == 1.0:
        return text
    out = []
    for line in text.splitlines():
        m = _LEG_RE.match(line)
        if m and m["net"] in nets:
            n, k = m["net"], m["k"]
            line = f"R{n}_t{k} {n}__t{k} {n} {si(m['val']) * factor:.12g}"
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def scale_cg_r(text: str, fc, fr) -> str:
    """Every ground-C card scaled by fc and every series-R leg by fr (both in
    (0, 1]). The two edits touch disjoint cards, so the order is immaterial
    (unit-tested)."""
    fc = validate_positive_fraction(fc, "ground-C")
    fr = validate_positive_fraction(fr, "series-R")
    p = parse(text)
    return scale_r(scale_cg(text, set(p["cg"]), fc), set(p["legs"]), fr)


def retained_r_ohm(text: str, nets=None) -> dict[str, float]:
    """Actual per-net series-R leg sum (ohm) present in a variant netlist."""
    legs = parse(text)["legs"]
    return {n: sum(v for _, v in legs.get(n, [])) for n in (nets or sorted(legs))}
