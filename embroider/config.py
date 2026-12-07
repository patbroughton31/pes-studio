"""Pipeline configuration.

Everything that affects the output lives here so the review loop (human or Claude)
only ever edits a YAML file - never stitches directly.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, fields, asdict
from pathlib import Path
from typing import Any

import yaml

PRESET_DIR = Path(__file__).resolve().parent.parent / "presets"

# Fabric adjustments applied on top of the config (only to values the user left at default).
FABRICS: dict[str, dict[str, Any]] = {
    "woven": {},
    "knit": {"pull_comp_mm": 0.4, "underlay": "full"},
    "fleece": {"pull_comp_mm": 0.45, "underlay": "full"},   # sweatshirt fleece / hoodies
    "towel": {"pull_comp_mm": 0.4, "underlay": "full"},
    "denim": {"pull_comp_mm": 0.25},
}


@dataclass
class Config:
    # --- size / hoop -------------------------------------------------------
    width_mm: float = 90.0              # final design width (height follows aspect)
    height_mm: float | None = None      # if set, design fits inside width x height
    hoop_mm: tuple[float, float] = (130.0, 180.0)  # 5x7" default; 100x100 = 4x4
    hoop_margin_mm: float = 8.0
    px_per_mm: float = 10.0             # working raster resolution

    # --- image interpretation ---------------------------------------------
    mode: str = "logo"                  # logo | photo | text
    max_colors: int = 6                 # threads (excluding background)
    palette: list[str] | None = None    # fixed colors (hex) - overrides k-means
    merge_delta_e: float = 10.0         # merge clusters closer than this (CIE76)
    merge: list[list[str]] = field(default_factory=list)   # [[hexA, hexB], ...] -> A absorbs B
    drop: list[str] = field(default_factory=list)          # colors not to stitch
    background: str = "auto"            # auto | keep | grabcut | "#rrggbb"
    # background-coloured areas enclosed by these colours ARE stitched (e.g. white text
    # inside a dark banner) - the rest of the background is left as bare fabric
    stitch_background_inside: list[str] = field(default_factory=list)
    denoise: int = 2                    # 0 = off, higher = stronger
    smooth_px: int = 2                  # majority-filter radius on the label map
    min_region_mm2: float = 1.5         # smaller islands are absorbed by neighbours
    fill_holes_mm2: float = 0.0         # holes smaller than this inside a shape are filled
                                        # (tiny gaps in art read as pinholes in thread)
    min_feature_mm: float = 0.0         # remove spurs/slivers thinner than this (0 = off)
    max_spur_mm2: float = 0.4
    close_gaps_mm: float = 0.0          # close slits/notches narrower than this within a shape
    widen_slits_mm: float = 0.0         # instead: open long thin slits in the art (e.g. between an
                                        # ear and an antler) to at least this width so they sew           # ...but only small ones (keeps long thin tines/tails)
    simplify_mm: float = 0.08

    # --- stitch parameters -------------------------------------------------
    fabric: str = "woven"               # woven | knit | fleece | towel | denim
    # Densities calibrated against a real sew-out (Oakdale, 2026-11): 0.38 mm rows left
    # fabric showing with 40 wt thread. 0.32 / 0.30 reads solid at thread_width_mm 0.30.
    density_mm: float = 0.32            # fill row spacing
    stitch_len_mm: float = 3.0          # fill stitch length
    satin_density_mm: float = 0.40     # needle spacing along each satin edge
    satin_max_width_mm: float = 6.5     # wider shapes become fill
    run_max_width_mm: float = 0.9       # thinner shapes become bean/running stitch
    run_len_mm: float = 2.0
    pull_comp_mm: float = 0.3
    overlap_mm: float = 0.4             # earlier colour tucks this far under a later one
    underlay: str = "auto"              # none | light | auto | full
    fill_angle: float | None = None     # None = automatic per region
    # auto fill angles restricted to 0/45/90/135: rows then sit exactly on the machine's 0.1 mm
    # grid (no hairline gaps from rounding drift between rows)
    grid_angles: bool = True
    min_stitch_mm: float = 0.3
    max_stitch_mm: float = 7.0
    trim_mm: float = 0.6                # gaps between separate shapes longer than this get a trim
                                        # (an uncut jump leaves a loose thread across the fabric)
    tie_stitches: bool = True

    # --- layout / extras ----------------------------------------------------
    color_order: list[str] = field(default_factory=list)   # hex list, first sewn first
    border: dict | None = None          # {"color": "#000", "type": "run|satin", "width_mm": 1.2}
    edge_run: bool = False              # crisp running stitch round each fill region
    # re-set text with a real font instead of tracing it (small logos), e.g.
    # [{replace_inside: "#545454", text: "OAKDALE", height_mm: 5, color: "#ffffff"}]
    lettering: list[dict] = field(default_factory=list)

    # --- overrides -----------------------------------------------------------
    # keyed by hex (nearest output colour within dE 20) or by region id ("r12")
    # values: {type: fill|satin|run|skip|absorb, angle: deg, thread: "#hex"}
    #   skip   = don't sew (bare fabric shows through)
    #   absorb = merge into the surrounding region (detail disappears into the background shape)
    overrides: dict[str, dict] = field(default_factory=dict)

    # --- rendering ------------------------------------------------------------
    fabric_color: str = "#f4f1ea"
    # How wide one thread lies on fabric. Drives previews and the Fullness check.
    # 0.30 mm calibrated from a real 40 wt sew-out; adjust from future sew-outs.
    thread_width_mm: float = 0.30

    # ------------------------------------------------------------------------
    @classmethod
    def from_dict(cls, data: dict | None) -> "Config":
        data = dict(data or {})
        preset = data.pop("preset", None)
        base: dict = {}
        if preset:
            base = load_yaml(PRESET_DIR / f"{preset}.yaml")
            base.pop("preset", None)
        base.update(data)
        known = {f.name for f in fields(cls)}
        unknown = set(base) - known
        if unknown:
            raise ValueError(f"Unknown config keys: {sorted(unknown)}")
        if "hoop_mm" in base and base["hoop_mm"] is not None:
            base["hoop_mm"] = tuple(base["hoop_mm"])
        cfg = cls(**base)
        cfg._apply_fabric(set(base))
        cfg._validate()
        return cfg

    @classmethod
    def load(cls, path: str | Path | None) -> "Config":
        return cls.from_dict(load_yaml(path) if path else {})

    def _apply_fabric(self, explicit: set[str]) -> None:
        if self.fabric not in FABRICS:
            raise ValueError(f"fabric must be one of {list(FABRICS)}")
        for k, v in FABRICS[self.fabric].items():
            if k not in explicit:
                setattr(self, k, v)

    def _validate(self) -> None:
        if self.mode not in ("logo", "photo", "text"):
            raise ValueError("mode must be logo | photo | text")
        if self.underlay not in ("none", "light", "auto", "full"):
            raise ValueError("underlay must be none | light | auto | full")
        if not 0.25 <= self.density_mm <= 1.5:
            raise ValueError("density_mm should be between 0.25 and 1.5")
        if self.max_colors < 1:
            raise ValueError("max_colors must be >= 1")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["hoop_mm"] = list(self.hoop_mm)
        return d

    def copy(self) -> "Config":
        return copy.deepcopy(self)


def load_yaml(path: str | Path) -> dict:
    with open(path) as fh:
        return yaml.safe_load(fh) or {}


def dump_yaml(data: dict, path: str | Path) -> None:
    with open(path, "w") as fh:
        yaml.safe_dump(data, fh, sort_keys=False)
