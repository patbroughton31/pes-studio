# pes-studio

Turn images into PES embroidery files that stitch out well on Brother / Baby Lock machines.

**Two layers:**

1. **A deterministic Python pipeline** (`embroider` CLI) does all of the geometry:
   - colour reduction, region cleanup and vectorising
   - tatami fills with underlay and pull compensation
   - satin columns along each stroke's centre line, and bean/running stitch
   - travel routing inside shapes (few trims), tie-in/tie-off stitches, colour ordering
   - PES v6 export
   - a realistic preview rendered *from the PES file itself*, plus a QA report
2. **A Claude skill** (`.claude/skills/embroider/SKILL.md`) closes the loop. Claude looks at the preview next to the original, checks it against an embroidery checklist, edits **only the YAML config**, and re-runs. It stops after 2–4 rounds.

Why both? Writing a *valid* PES is easy. Making a *good* one means judging which colours to merge, which details to drop, where outlines go, and which way the fill should run. Scripts get those calls wrong in predictable ways. Claude never writes stitches; it only adjusts settings.

The real ground truth is still a test stitch-out. Log results in `feedback/stitchouts.md` so the defaults improve over time.

## Example output

![cartoon: original vs stitch preview](examples/output/cartoon_preview.png)

![text: original vs stitch preview](examples/output/text_preview.png)

`examples/oakdale/` is a real customer logo taken through a sew-out and fixes. It has a 3.7" chest config (`config.yaml`), a 3" men's hoodie config (`hoodie_3in.yaml`), a 2" black + tan-banner olive hoodie config (`hoodie_2in_tan.yaml`) and a 1.5" minimal hoodie config (`hoodie_1.5in.yaml`).

`examples/output/cartoon.pes` is the matching machine file (80 x 99 mm, 5 threads).

## Install
```bash
pip install -e ".[dev]"
```

## Use
```bash
embroider convert examples/cartoon.png -p cartoon -w 80 -o out/flower
embroider text "Pat" --height-mm 25 --color "#1d2a6b" -o out/name
embroider convert my_dog.jpg -c out/dog/config.yaml -o out/dog
embroider inspect existing_design.pes -o out/check
```
Each run writes:
- `<name>.pes`: copy this to a USB stick for the machine
- `preview_side_by_side.png`: the original next to the simulated stitching
- `preview.png` and `preview_jumps.png` (jumps and trims in red)
- `regions.png`: region ids and types, for overrides
- `tiles/`: 3×3 high-zoom close-ups covering every corner and border
- `strays.png`: automatically detected stray stitches (travel lines, fans, crossings), circled
- `report.md` / `report.json`: size, stitches, trims, density, threads (with the nearest Brother thread), warnings
- `config.used.yaml`

### With Claude Code
Open Claude Code in this repo and say something like *"embroider ~/Pictures/logo.png at 4 inches wide for a t-shirt"*. Claude picks up the `embroider` skill automatically. It runs the pipeline, reviews the previews, iterates, and hands back the PES file with a thread list.

## Config
All knobs live in `embroider/config.py`, with presets in `presets/` (`logo`, `cartoon`, `text`, `photo`). Example:
```yaml
preset: cartoon
width_mm: 80
hoop_mm: [130, 180]        # 5x7"; use [100, 100] for 4x4
fabric: knit               # woven | knit | towel | denim (adjusts density, pull comp, underlay)
palette: ["#ee7fb0", "#ffd23f", "#151515", "#3f9b3a"]   # exact thread colours (optional)
color_order: ["#ffd23f", "#ee7fb0", "#3f9b3a", "#151515"]
overrides:
  "#ee7fb0": {angle: 60}   # by colour
  r12: {type: satin}       # by region id from regions.png
border: {color: "#000000", type: satin, width_mm: 1.2}
lettering:                 # re-set text with a single-stroke satin font (small logos)
  - {replace_inside: "#545454", text: "OAKDALE", height_mm: 5.0, color: "#ffffff"}
overrides:
  r11: {scale: 1.3, move_mm: [-2, -1], thicken_mm: 0.2}  # enlarge / move / thicken thin parts
  r9: {replace_with: assets/goose_flying.png, width_mm: 10, rotate: 8}  # swap in clean art
```
Defaults are calibrated from a real sew-out: `thread_width_mm: 0.30`, fill rows 0.32 mm, satin needle spacing 0.40 mm, and `overlap_mm: 0.4` between touching colours. Fabrics: `woven`, `knit`, `fleece` (hoodies), `towel` and `denim`.
The symptom-to-setting table is in `.claude/skills/embroider/SKILL.md`.

## Limitations / roadmap
- Satin at complex letter junctions is decent but not hand-digitized quality. Script fonts and fonts under 6 mm are hard.
- Photos come out stylised and posterised, not photo-real. Expect several review rounds.
- No applique, 3D foam, or gradient blending fills yet.
- Assumes a single hoop position (no multi-hoop splitting).
- Ink/Stitch (https://inkstitch.org) is an excellent free tool for hand-tuning a design further, and it opens PES files.

## Tests
```bash
python -m pytest -q
python examples/make_samples.py   # regenerate the sample images
```
