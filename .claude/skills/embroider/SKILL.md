---
name: embroider
description: Turn an image (logo, clip art, cartoon, text/monogram, or photo of a pet/person) into a PES embroidery file for a Brother / Baby Lock machine, then review the stitch preview and iterate on the config until it looks good. Use whenever the user wants to digitize an image, make a PES/DST file, or fix an embroidery design that stitched out badly.
---

# Embroider: image -> good PES

The Python pipeline (`embroider` CLI in this repo) does **all** stitch generation.
Your job is the part scripts are bad at: judging the result and choosing better settings.
**Never hand-edit stitches or the PES file. Only edit the YAML config and re-run.**

## 0. Setup (once per session)
```bash
pip install -e .            # from the repo root; provides the `embroider` command
```

## 1. Gather requirements (ask only what you can't infer)
- **Finished size** (width or height in mm/inches). Default 90 mm wide.
- **Hoop** - default 5x7" (`hoop_mm: [130, 180]`). 4x4 = `[100, 100]`, 6x10 = `[160, 260]`, 8x12 = `[200, 300]`.
- **Fabric**: woven (default) / knit (t-shirts, polos) / fleece (hoodies, sweatshirts) / towel / denim -> `fabric:`.
- **Thread colours** they own or want, if any -> `palette:`.
- **Garment colour.** Always ask; it decides contrast. Preview on it with `fabric_color: "#hex"`. Warn when a thread is close to the garment (black on black or navy, charcoal on dark olive, white on cream). A white or light design element on a light garment is the same kind of problem.
- **Recolouring** (e.g. "make the red black"): keep the *source* colour in `palette` so the shapes are detected exactly as before, and change only the thread: `overrides: {"#a61e1e": {thread: "#000000"}}`. Don't put the new colour in the palette; that changes how the image is split into regions.
- **Where it goes** (sets size and fabric when no size is given):
  - Left chest on a shirt or polo: 3–4" (75–100 mm) wide, `fabric: knit`.
  - Hoodie or sweatshirt left chest: **men's 3–3.5" (76–90 mm) is standard**; women's and youth 2.5–3"; fleece max about 4×4". 1.5" is a deliberate minimal "tag" look that loses detail. `fabric: fleece`. Under 2", see 1a-2.
- **Sanity-check every requested size against garment norms, and say so before building.** E.g. "1.5" is small for a men's hoodie; 3" is typical". Offer the standard size alongside, rather than silently doing either.
  - Hat front: about 2.25" (57 mm) tall.
  - Full shirt back: 10–12" (needs a big hoop).
  - Towels: `fabric: towel`.
- Look at the image yourself first and classify it: logo / cartoon / text / photo.
- When a request forces a real trade-off, ask with a few concrete options and a recommended one. Examples: a tiny size that can't keep everything, adding a thread colour, or what to do with a detail that sews badly. The Oakdale 1.5" version: the user picked "simplified + readable text", "white satin letters (3rd thread)" and "clean up AND fewer/bigger geese".

## 1a. The background is the garment (default)
**Unless the user explicitly asks for it, never stitch the image's background colour.** The shirt or fabric colour shows through instead. That includes background-coloured details *inside* the design, like white letters on a dark banner or white gaps between frame lines. They become knockouts where the fabric shows. This saves a thread and keeps the design lighter.
- Knocked-out letters need strokes of about 1.5 mm or more, or the fill closes them up. Smaller knockout text: absorb it (see 1b).
- Tell the user once, briefly, that background-coloured areas will be the shirt colour. Only add a background-coloured thread (`stitch_background_inside`) if they ask.
- To skip or absorb individual knockout details, first make them regions with `stitch_background_inside: ["#surroundinghex"]`. Then set `overrides: {"#ffffff": {type: skip}}`, plus `rNN: {type: absorb}` for the ones too small to keep.

## 1a-2. Small logos (under ~2" / 50 mm: hat fronts, hoodie or polo breast)
Research basis: Melco small-lettering guide, Impressions magazine, ASI, left-chest spec sheets.
- **Text:** cap height ≥ 5 mm (0.20"), strokes ≥ 0.75 mm. Traced text below ~8 mm is unreadable. **Re-set it** with `lettering:` (single-stroke satin font, like commercial machine fonts):
  ```yaml
  lettering:
    - {replace_inside: "#545454", text: "OAKDALE", height_mm: 5.0, color: "#ffffff"}
  ```
  This absorbs everything drawn inside the container shape (old letters, thin frame gaps) and lays the new text as satin on top. It uses the bundled Hershey single-line font, centre-walk underlay and ~15% pull comp.
  Options:
  - `style`: `stroke` (default under 10 mm: satin columns along each stroke of a single-line font) or `outline` (traced font outline; only for big text).
  - `stroke_mm`: column width (default 0.2 × cap height, minimum 0.9).
  - `letter_gap_mm`: spacing between letters.
  - `stroke_font`: Hershey font name (default `futural`).
  - `offset_y_mm`: nudge the text up or down.
  - `fill_width`: fraction of the container width the text may use (default 0.78; text is condensed to fit).
  - `density_mm`: satin needle spacing (default 0.40).

  Why stroke style: satin traced from a glyph's *outline* fans and tangles at every corner of a 1 mm stroke, as the first 1.5" attempt showed. Commercial machine fonts are digitised as satin along stroke centre lines; single-line fonts give exactly that.
- **Knockout text can't survive at this size.** Use a contrasting thread colour for the letters, and ask the user before adding a thread.
- **Drop** every line under 0.75 mm, details under ~2 mm, and tiny ornaments. Keep the silhouette and one focal element.
- Set `px_per_mm: 20` for a finer working raster. **Region ids change with it**, so regenerate `regions.png` before writing `rNN` overrides.
- Fabric: `fleece` for hoodies and sweatshirts. Tell the user: water-soluble topping on top (stops stitches sinking into the pile), plus cut-away backing.

## 1b. Simplify for the size (artistic licence, on by default)
Small designs can't hold fine detail. **Unless the user explicitly asked to keep something, remove or merge details that won't sew well at the final size, and always tell them what you removed.**

Minimums at final size (measure in `report.md` / regions table, `h` = region height):

| Element | Minimum to keep |
|---|---|
| Lettering (cap height) | ~5 mm. Under ~4 mm: remove it. |
| Satin line width | 1 mm (thinner: bean stitch if it's a long simple line, otherwise remove) |
| Hairline details (hooks, whiskers, thin swirls) | Under 0.8 mm wide: remove |
| Isolated dots / specks | ~2 mm across |
| Gaps between shapes | ~1 mm (else they fill in; merge the shapes) |

How to remove things:
- `overrides: {r12: {type: skip}}` leaves bare fabric. Use it for things sitting on the background (small text under a logo, tiny ornaments).
- `overrides: {r12: {type: absorb}}` merges the detail into the shape around it. Use it for things *inside* another shape (small text on a banner, specks on a fill). Skipping those would leave letter-shaped holes.

In the final message, list every removal in plain language, for example: *"Removed 'EST. 2021' and the fish hooks (2.5 mm tall, too small to sew); 'OUTDOORS' merged into the banner (3.3 mm letters)."* Also say what size or hoop would let them stay.

## 2. First pass
Create `out/<name>/config.yaml`:
```yaml
preset: cartoon        # logo | cartoon | text | photo
width_mm: 90
fabric: woven
```
Run:
```bash
embroider convert path/to/image.png -c out/<name>/config.yaml -o out/<name>
```
For text/monograms: `embroider text "ABC" --height-mm 25 --color "#1d2a6b" -o out/<name> [--font file.ttf]`.

## 3. Review (every round)
Open and actually look at, in this order:
1. `out/<name>/preview_side_by_side.png`: original vs. simulated stitching.
2. `out/<name>/regions.png`: every region with its id and type (`r12F` = fill, `S` = satin, `R` = running).
3. `out/<name>/report.md`: size, stitch count, trims, density, threads, warnings.
4. **Every tile in `out/<name>/tiles/`** (3×3 grid at 18 px/mm: `00_top_left.png` … `22_bottom_right.png`). This is mandatory before delivering. Open all nine and check every corner and border: outline corners, satin frame corners, where strokes meet, knockout letter edges, shape tips, and where colours touch. Edge problems are invisible in the full preview.
5. **`out/<name>/strays.png`** and the **Stray stitches** line in `report.md`. The pipeline automatically finds visible stitches that run against their neighbours (stray travel lines, exposed underlay, fanned satin, crossed junctions) and circles them. **The target is 0.** For each one left, zoom in (crop the 20 px/mm render at its mm position), then fix it, or explain to the user why it's harmless (e.g. a 1 mm stub at a goose wingtip).
6. `out/<name>/preview_jumps.png` (red lines = jumps/trims) if trims are high.

What "clean" looks like in the close-ups, and what to do when it isn't:

| Defect in close-up | Cause | Fix |
|---|---|---|
| Edges stair-step, with long loose stitches lying along an edge | Fill rows nearly parallel to a long edge | The auto angle avoids this. If it persists, override `angle` to meet that edge at 45–90° |
| Thin stray lines crossing a finished fill | Travel stitch sewn on top of finished stitching | Automatic: travel is routed through not-yet-sewn area (later stitching hides it). If over 1.5 mm would show on finished work, the machine trims instead. If a line still shows, it's a pipeline bug: fix the code |
| Long straight line cutting across a concave edge (often in underlay) | Row-to-row link cutting the corner of an inward-curving edge | Automatic: links follow the outline. If seen again, it's a pipeline bug |
| Satin fans or crosses itself at a sharp corner (frames, borders) | One column bent round a sharp turn | Automatic: columns split at turns over 50° into straight legs. One leg runs through the corner, the other stops at its edge |
| Crossed threads where one stroke meets another (T-junctions) | Ending column's stitches lie across the through column | Automatic: the ending column stops at the other column's edge |
| Thin line along the middle of a satin column | Underlay sewn **after** the satin | Was a bug (reversed satin sequences); fixed. If seen again, it's a pipeline bug |
| A dent/bite in a shape's edge where a removed detail touched it (e.g. a hook that overlapped an outline) | The detail was drawn on top of the shape; removing it left its footprint as fabric | Automatic for `rNN: {type: skip}`: the neighbour's edge is straightened inside the detail's footprint and halo. Only when the detail touched the shape briefly (drawn over it); a sliver lying in a gap is left open. Check `report.md` notes for "edge healed" |
| User reports a notch/indent/odd shape | Could be the artwork, or the pipeline | **Before changing anything, overlay the intended region outline on the render and compare with the source crop at the same spot** (see the lessons learned). Fix the pipeline only if the stitches deviate from the source; if the shape is in the artwork, say so and offer to simplify it |
| Small shapes sewn as blobs (birds, animals) | Tatami on tiny irregular shapes, **or the source simply doesn't contain the structure** (low-res art: necks and heads are 2–3 px smudges) | 1. Overlay the extracted polygons on a zoomed source crop to see whether wings/neck/head really exist. 2. Look for fused shapes (two birds touching = one region), and drop those. 3. Automatic small-silhouette rule (fill 8–60 mm², width varies: short stitches, no underlay, outline). 4. `scale`, `move_mm`, `thicken_mm` (thin parts only). 5. If the structure isn't in the source: **`replace_with:` a clean silhouette PNG** (e.g. `assets/goose_flying.png`, with `width_mm`, `rotate`, `flip`, `edge_run: false`). Rows then run along the new shape's length. Edits never cover other shapes, and keep 0.8 mm from same-colour shapes |
| Thin thread linking two separate shapes | Short jump left uncut | `trim_mm` defaults to 0.6: every gap between separate shapes is trimmed |
| Satin looks like a zigzag/sawtooth | Stitches crossing on a diagonal | Fixed: satin is a0 b0 a1 b1 (straight across, step on return). `satin_density_mm` = needle spacing on one edge (0.40) |
| Satin fanning round a very tight U-turn, or at small letter terminals ("S" ends) | Turn radius smaller than the stroke width | Known limitation. Override that region to `type: fill`, make the design bigger, or explain it to the user |
| Tangled, criss-crossing satin on a blob (birds, animals, counters) | Satin on a shape whose width varies | `type: fill` for that region or colour (auto-rule: satin only when width variation ≤ 0.22) |
| Hairline lines poking out of narrow tips | Underlay wider than the top stitching | Underlay is automatically off for shapes under 3 mm wide. Otherwise `underlay: light` |
| Letter-shaped holes where a detail was removed | `type: skip` on something inside a shape | Use `type: absorb` instead |
| Knockout letters closing up | Strokes under ~1.5 mm | Make the design bigger, or absorb the text |

Then score it against this checklist:

| Check | Good looks like |
|---|---|
| Colours | Every important colour is present. No near-duplicate threads. Each thread has >100 stitches. |
| Key features | Eyes, nose, mouth, text and logo marks are readable at the final size. |
| Specks | No confetti of tiny fill regions. Trims are roughly under 4 per colour. |
| Thin parts | Lines are at least 1 mm (satin) or use run/bean stitch. Nothing important vanished. |
| Outlines | Dark outlines are satin or bean stitch and are sewn **last** (on top). |
| Texture | Adjacent large fills use different angles, so the design doesn't look flat. |
| Density | No "dense area" warning above a few mm². No large 3+ layer stacks. |
| Size | Fits the hoop. Stitch count is plausible (about 1,500–2,500 per sq in of fill). |
| Fullness | report.md "Fullness" 0–2%: no fabric showing inside anything meant to be stitched. Knockouts and background don't count |
| Clean edges (all 9 tiles) | Every corner and border checked. Straight, even edges; no stray lines, fans, crossed junctions or poking underlay |
| Stray stitches | 0 in report.md, or each remaining one inspected and explained to the user |

## 4. Fix (edit config only), then re-run
Symptom -> knob:

| Symptom | Change |
|---|---|
| Two similar colours merged that should be separate | Raise `max_colors`, lower `merge_delta_e`, or set an exact `palette:` (most reliable) |
| Too many similar threads | `merge: [["#keep", "#absorb"]]` or lower `max_colors` |
| Background got stitched | `background: auto` / `"#hex"` of the background / `grabcut` (photos) |
| Unwanted colour (shadow, AA fringe) | `drop: ["#hex"]` |
| User explicitly wants background-coloured details sewn (e.g. white thread for text on a dark banner) | `stitch_background_inside: ["#bannerhex"]` (otherwise they stay as fabric knockouts; see 1a) |
| Detail too small to sew | See 1b: `type: skip` (on background) or `type: absorb` (inside a shape) |
| Speckles / too many trims | Raise `min_region_mm2` (1.5 -> 3), raise `smooth_px`, raise `denoise` |
| Lost small feature (eye highlight, thin line) | Lower `min_region_mm2`, lower `smooth_px`, or make the design bigger |
| A region looks wrong as fill / satin | `overrides: {r12: {type: satin}}` or `{type: fill, angle: 30}` |
| Whole colour should change type or angle | `overrides: {"#151515": {type: satin}}` |
| Flat look / all rows parallel | Per-region `angle` overrides that follow the shape (fur direction, petals radiating) |
| Wrong layering (outline under fill) | `color_order: ["#light", "#mid", "#outline"]` (first sewn first) |
| Thread colour should differ from image colour | `overrides: {"#e07fb0": {thread: "#ff69b4"}}` |
| Gaps between colours | `overlap_mm` (default 0.4: the earlier colour tucks under the later one) and `pull_comp_mm` (0.4 knit, 0.45 fleece) |
| Light thread on a dark garment (tan/cream/white on olive, navy, black) | Every gap between rows shows the dark fabric | Per-colour density: `overrides: {"#hex": {density_mm: 0.27}}`. Also check each colour at high zoom on the garment colour; the overall Fullness number can hide one thin colour |
| Olive/fabric pinholes inside a shape (tiny gaps between antler tines, etc. in the art) | At small sizes those gaps are a few tenths of a mm: they read as holes, not detail | `fill_holes_mm2: 4–6` fills holes smaller than that (big holes like an outline's interior are kept) |
| Hair-thin burrs/ticks on an edge | Art details (an antler tip poking past an outline) shrunk below sewable width | `min_feature_mm: 0.6` removes thin spurs, but only small ones (`max_spur_mm2`, default 0.4). **Without the area cap it chopped real antler tines**: always re-check tiles after enabling it |
| Hairline streaks of fabric between fill rows (light thread on dark garment) | The file stores points on a 0.1 mm grid; rows at arbitrary angles get rounded differently, so neighbours drift apart | Automatic: auto angles snap to 0/45/90/135 (`grid_angles: true`) and rows sit exactly on grid lines. For a manual `angle`, use one of those four. Row spacing never rounds looser than asked |
| Wedges of bare fabric at fill corners | (Was a bug) the exporter dropped short stitches at row turnarounds | Fixed: short stitches are only merged in straight runs, never where the path turns |
| Thin slits in the art (ear/antler) vanish or turn into lumps | Below sewable width at small sizes | Don't fill them (`close_gaps_mm` made the deer lumpy). Open them deliberately (`widen_slits_mm`), or for important features **edit the art** (next row) |
| Features that should match don't (ears, eyes, antlers) | Asymmetric source art, worse after shrinking | **Edit the art with a small script** and digitize the edited copy (`examples/oakdale/make_2in_art.py`): mirror the better-fitting side across the centre line, and cut a ~1.2 mm gap where a feature must read as separate. Region ids usually stay stable; verify in report.md |
| Fullness > 2% | Lower `density_mm` (defaults are already sew-out calibrated: fill 0.32, satin spacing 0.40). Check `thread_width_mm` matches reality |
| User wants it "tight" / "full" / no fabric showing | The defaults do this now (calibrated from a real sew-out). Verify Fullness is 0–2%. If a sew-out still shows fabric, lower `thread_width_mm` (e.g. 0.28) so the check gets stricter, then lower `density_mm` until it passes |
| Puckering / too stiff | Raise `density_mm` slightly (0.32 -> 0.35) and use `underlay: auto` or `light`, then re-check Fullness. Also stabiliser advice (cut-away, hoop taut not stretched) |
| Ragged fill edges | `edge_run: true` (runs on the finished, pull-compensated edge) or add a `border:` |
| Gaps in a knockout letter edge, or underlay showing round knockouts | "full" underlay (knit/fleece default) shows at hole edges | `underlay: auto` for designs with knockouts |
| Want a cartoon outline around everything | `border: {color: "#000000", type: satin, width_mm: 1.2}` |

Notes:
- Region ids (`r12`) are only stable while upstream settings (colours, size, `px_per_mm`, min_region, smoothing) stay the same. Prefer colour-keyed overrides, and re-check `regions.png` after changing those settings.
- An explicit `palette:` makes colour results deterministic. Use it once you know the colours you want.
- Change 1–3 things per round so you can tell what helped.

Stop when the checklist passes, or after about 4 rounds. Then tell the user what is still imperfect.

## 4b. Reviewing a real sew-out photo (most valuable feedback there is)
Compare the photo with `preview_side_by_side.png` and map each symptom to its cause:

| Photo shows | Cause | Fix |
|---|---|---|
| Fabric visible between fill rows; underlay crosshatch visible | Rows too far apart for the real thread width | Lower `thread_width_mm` (calibration) and `density_mm`. Defaults are now 0.30 / 0.32 |
| Gap between two colours that should touch | Fabric pull, no overlap | `overlap_mm` 0.4–0.6, `pull_comp_mm` up |
| Small shapes became blobs | Tatami on tiny irregular shapes | Small-silhouette rule (automatic). Also `scale`/`move_mm`/`smooth_mm`/`thicken_mm` overrides, or fewer bigger elements |
| Wavy outlines, puckering | Pull and too little stabiliser | Cut-away stabiliser, `underlay: auto`, slightly lower density |
| Thread loops or bobbin showing on top | Machine tension (not the file) | Tell the user to adjust tension or rethread |

How to diagnose a sew-out:
1. **Measure what the file actually told the machine before blaming anything:** read the PES back with pyembroidery and histogram the stitch lengths and settings.
2. **Re-run the coverage check on the sewn file at the current `thread_width_mm`.** If it says "full" but the photo shows fabric, the calibration is wrong; fix that first. Sew-out 1 scored 0% at 0.42 mm thread and 6.9% at 0.30 mm, which matched the photo.
3. Then fix the design, re-check, and save the photo to `feedback/` next to the log entry.

Log every sew-out in `feedback/stitchouts.md` (fabric, stabiliser, key settings, what was wrong, what changed).

## 5. Photos (pets, portraits)
- Photos can't be stitched literally. Aim for a **stylised, posterised** look.
- Use `preset: photo`. Remove the background (`background: grabcut` if the border isn't uniform).
- Use 4–7 colours. Pick a `palette:` by eye: shadow, mid, highlight of the main colour, plus eyes/nose.
- Protect the eyes: keep the eye colour in the palette and lower `min_region_mm2` if they vanish.
- Point fill angles along fur direction with region overrides. This is the single biggest quality gain for pets.
- Bigger is better: under 70 mm wide, faces lose detail fast.

## 6. Deliver
Only deliver after all nine tiles are reviewed and the stray count is 0 or explained. Give the user:
- The `.pes` path and `preview_side_by_side.png`.
- The thread list from `report.md` (sewing order + nearest Brother thread names).
- Size, stitch count and sew time.
- Stitch-out tips:
  - Stabilizer: cut-away for knits and fleece, tear-away for stable wovens. Water-soluble topping for towels and fleece (stops stitches sinking into the pile).
  - Thread order: give the colour change sequence, including any thread added for lettering. Say when a colour has no close Brother match.
  - Do a test on scrap of the same fabric.
  - Transfer: USB stick or the machine's app. The PES goes at the root of the stick or in a folder the machine browses.

Then ask how the test stitch-out went. Record their notes in `feedback/stitchouts.md` with the config used. If the same problem repeats across designs (e.g. always puckers on knits), propose changing the defaults in `embroider/config.py` or a preset.

## 6b. Lessons learned (keep adding to this)
Real jobs teach things the code didn't know. Add the lesson here, and if it's mechanical, fix it in the pipeline too.
- **Oakdale Outdoors chest logo** (`examples/oakdale/`, 4×4 hoop, knit shirt):
  - Low-res sources (~600 px) are fine for flat-colour logos. Set an exact `palette:` from the measured colours so anti-aliasing doesn't add junk threads.
  - Images can have a 1 px dark frame line on one edge. It is now stripped automatically; check `regions.png` for leftovers anyway.
  - At 95 mm wide, text under ~3.5 mm tall and the 0.6 mm hook lines were unsewable. Text sitting on a banner was absorbed; text on the background was skipped. Every removal was listed for the user.
  - The image's white = shirt colour (default), so white letters became knockouts. Two threads instead of three.
  - Geese silhouettes looked tangled as satin. That led to the width-variation rule (satin only for even-width strokes).
  - Rows parallel to the Missouri outline's long straight edges looked ragged. That led to edge-aware auto fill angles.
- **General:**
  - The full-size preview hides edge problems. Judge cleanliness from **all nine tiles** plus the stray detector, never from the overview.
  - Corner-and-border pass on Oakdale (user asked that every corner and border be clean). The tiles and detector found five classes of defect, all fixed in the pipeline:
    1. Travel lines over finished fill: now routed through unsewn area, or trimmed.
    2. Underlay row links cutting across a concave edge (a 16 mm line on the Missouri outline): now follow the outline.
    3. Satin frame corners fanning: columns now split at sharp turns.
    4. A centre-walk underlay sewn on top of satin, because a whole satin sequence could be reversed: never reversed now.
    5. A closed satin loop (the banner frame) treated as having free ends, which spoiled one corner.
    Result: 1 harmless flag (a goose wingtip stub). The report's trim count had also been doubled by the PES encoding; it now counts real cuts.
  - Trims are invisible (the machine cuts the thread). Stray lines are not. Prefer a trim over any visible travel.
  - **Removing a detail can damage its neighbours.** The left fish hook overlapped the red outline. Skipping it left a 0.4 mm × 4 mm bite in the bar, which the user spotted. Fixed by edge healing (see the defect table). Two things went wrong on the way, so check for them:
    (a) Morphological closing doesn't fill shallow, wide dents. A local convex hull of the edge does.
    (b) Healing must not touch colour-wide knockouts (it filled the OAKDALE letters once), or slivers lying in gaps (it closed a banner-frame gap).
    After any change that alters shapes, re-check all tiles and the stray count.
  - **Verify a reported defect against the source first.** The user flagged a notch at the Missouri bootheel. An overlay of the region outline on the render, next to the source crop, showed the ">" notch is in the artwork and the stitches follow it. Show the user that comparison, and offer to simplify it rather than "fixing" the artwork silently.
  - How to inspect any spot precisely: render the PES at 20–30 px/mm, convert image-mm to render pixels (pattern coordinates are centred on the design), crop ±5–10 mm, and draw the region polygons on top. Colouring stitches by sewing order shows which section, underlay or travel a line belongs to.
  - Ask where the design goes (chest, hat, back) to set size and fabric.
  - "Tight" means dense, solid coverage with **no fabric showing inside stitched areas** (the user's standard). *Superseded:* at the time, 0.36/0.38/0.40 mm rows all scored ~0% Fullness, but the preview then assumed 0.42 mm thread. The real sew-out at 0.38 showed fabric. Still true: use the loosest density that reads full **at the calibrated thread width**. Denser adds pull and puckering without looking fuller.
  - Travel lines over finished fill are very visible (the user spotted one cutting from the "O" to the banner edge). The rule is now: underlay travel may cross the interior (it gets covered); top-stitch travel may not. The cost was 26 -> 55 trims (all invisible) and about the same sew time. Clean beats fewer trims.
  - **Low-pucker but dense recipe for knit shirts** (current): calibrated defaults (fill rows 0.32, satin spacing 0.40, `stitch_len_mm: 3.0`) + `underlay: auto` + `overlap_mm: 0.4`. Oakdale v2: 1.3% Fullness, 10,700 stitches. *Superseded:* the earlier 0.38 / 0.36 recipe sewed with fabric showing. Still true: shorter stitches perforate knits more, and "full" underlay makes a stiff patch.
  - **Puckering risk on shirts** rises with large solid fills (anything over ~10 cm² in one piece), dense rows, and thin knits. When it's elevated, tell the user and give stabilizer advice: medium cut-away (or no-show mesh plus fusible for thin tees), hoop the shirt and stabilizer taut but not stretched, light spray adhesive, and a test on a scrap of the same shirt. Intentional knockouts (background-colour letters, gaps) still show the shirt; that's by design (see 1a). Going below ~0.34 mm risks stiffness and puckering on knits. Thread tension is a machine setting, not part of the file.
  - Brother's 64-colour chart lacks some colours (deep reds). Say so, and tell the user to pick their closest thread; the PES keeps the true colour.

- **Oakdale sew-out 1** (light woven, 2026-11): fabric showed through both fills, gap between banner and deer, geese were blobs. Root causes:
  - The preview drew thread 0.42 mm wide; real 40 wt thread lies about 0.30 mm wide, so "0% show-through" was false. The thread width is now calibrated to 0.30 everywhere (previews, Fullness, strays), and density defaults are fill 0.32 / satin 0.40 spacing.
  - No overlap between colours: `overlap_mm` added.
  - Geese 5 mm × 1.5 mm in tatami: small-silhouette rule + shape-edit overrides. They were also 0.7 mm apart, so only 2 could grow (kept 2, enlarged 1.3×).
  - "Full" underlay showed at knockout-letter edges; `underlay: auto` for that design.
  - The satin was a zigzag (diagonal crossings), and the min-stitch filter had silently been halving satin density: fixed.
  - **1.5" hoodie version:** text re-set with single-stroke lettering (traced 3.6 mm knockout letters are unsewable). Dropped geese, hooks and slivers. Fleece settings.
- **Stray-detector false positives that were fixed:** narrow satin is a zigzag, so stitches are now compared by their "folded" direction. Intentional outlines (a goose's edge run) can still be flagged: zoom in and explain them rather than removing the outline.
- **Tile contact sheets repeat a strip where tiles overlap** (e.g. "OAKDALLE"). That's the 40 px tile overlap, not the design. Check single tiles when in doubt.
- **Research pro tools when the user asks how they do it.** Commercial digitizing software (Hatch, PE-Design, Wilcom, Embrilliance) does several things this pipeline now copies, and some it doesn't yet:
  - Copied: keyboard fonts as satin columns (→ `lettering`), overlap between touching colours (→ `overlap_mm`), proportional pull compensation, auto-density, closest-point joins to cut trims, and underlay chosen by object size.
  - Not yet: knock-down stitches for towels/fleece and gradient fills. Mention these if relevant.
- **Oakdale geese v3** (user: "spread them out, pick ones with more definitive structure, not blobs"):
  - Zooming in showed v2's "biggest" goose (r11) was **two birds fused** into one region, so it could never look like a bird.
  - At 6 px/mm the source birds' necks and heads are 2–3 px. `smooth_mm` erased them, and the old whole-shape `thicken_mm` closed the gaps between wing and body. Both turned birds into "mittens".
  - Fixes:
    - `thicken_mm` now grows only parts under about 1 mm wide.
    - Don't smooth tiny silhouettes.
    - New `replace_with:` override swaps in clean art: `assets/goose_flying.png`, drawn by `assets/make_goose.py`, with broad wingtips because feather notches can't sew at 10 mm.
  - Layout: positions were found with a small search maximising the gap between birds (≥ 2.5 mm) and to other colours (≥ 1.3 mm). Final: 3 birds, 9.5–10.5 mm, slightly varied rotation so they read as a flock.
  - Outline (`edge_run`) dropped for these: at 10 mm an outline makes them look drawn, not solid.
- **Oakdale geese, final:** the user removed them. The clean replacement silhouettes "almost look like planes": at 8–10 mm a hand-drawn bird's raised wings + straight neck read as an aircraft. Lessons:
  - Swapping in generic clip-art rarely matches the artwork's style. Show the user first, and offer **removal** as an equally valid option.
  - Tiny wildlife silhouettes under ~12 mm wide rarely read well in thread. When a detail has needed 3+ rounds of fixes, propose dropping it.
  - The empty sky left behind is fine; the deer and outline carry the logo. The chest version went to 0 stray stitches.
- **Oakdale 2" black-on-olive hoodie** (`examples/oakdale/hoodie_2in_tan.yaml`): red → black via a `thread` override; banner kept charcoal; white satin OAKDALE 6 mm.
  - At 51 mm the banner frame is 0.5 mm and its white gaps would fill in. Frame and gaps were absorbed, and they merged into the neighbouring black shapes, so the banner got a clean **black border**: a happy accident worth keeping on a mid-tone garment.
  - Edge healing after removing a hook left a **loose dot** beside the outline (a sliver of the repair patch). Fixed: repair pieces must be solid and run ≥ 0.5 mm along the shape's edge.
  - The ids of the shapes to skip at 2" all differed from the 3" version. Always remap from `regions.png`.
- **Colour variations:** when the user is open on a colour, render 4–6 variants side by side **on the garment colour** and let them pick. Loop over `thread` overrides plus the lettering colour; see `examples/oakdale/variants_2in/`.
  - Light banners need dark letters; dark or saturated banners need white.
  - On olive, the stand-outs were blaze orange (hunting feel, strongest contrast), tan/khaki (outdoorsy, tonal) and cream.
- User chose **tan/khaki banner + black letters** (B) for the olive hoodie → `examples/oakdale/hoodie_2in_tan.yaml`. Brother's nearest is "Khaki" (dE 14); tell the user to match a tan/khaki thread they own.
- **"Will olive show through?" (2" tan version):**
  - Measured coverage colour by colour, then zoomed each one on olive.
  - The black fill was 2.3% → `density_mm: 0.30`.
  - The black letters on tan needed denser satin → lettering `density_mm: 0.32`.
  - The tan banner showed thin olive lines → per-colour `density_mm: 0.27`.
  - Overall Fullness went 1.8% → 0.7%, at 4,400 stitches.
- **Bumps on an outline where a removed detail touched it:** the edge repair used a convex hull of the shape clipped 1 mm around the detail. That pulled in a nearby wider part (the outline's junction with the banner), so the patch bulged outward. Now clipped to 0.3 mm. Always zoom in on every spot where something was removed.
- **"No olive, nothing weird" pass (2" tan):**
  - Reviewed all 9 tiles at 28 px/mm **on the garment colour**. Found 2 pinholes and a slit in the antlers, plus a hair-thin tick above the outline.
  - Fixed with `fill_holes_mm2: 6` and `min_feature_mm: 0.6` (with the area cap).
  - Remaining flags: outline corner and K/E stroke crossings (normal). Fullness 0.7%.
  - Generic rule: under ~2", always check for pinholes and burrs.
- **"Look around the lettering / no olive / ears look bad" (2" tan), lessons:**
  - Measure fabric show-through on a **magenta** fabric render and look at *where* it is. The overall % hid lined-up streaks.
  - Two root causes were in the code, not the settings:
    - export dropped short turning stitches, leaving corner wedges;
    - rows at non-grid angles drift after 0.1 mm rounding, leaving streaks.
  - Grid snapping first rounded spacing **up** (0.32 → 0.354 mm) and made other designs worse (1.3% → 4.3%). Always regression-check every example after a core change, and never overwrite saved example files before checking them.
  - Gap closing made the deer lumpy and the user said "goofy". When a change alters artwork shapes, look at a clean full view (not overlapping tiles, which also showed a fake "OAAKDALLE").
  - The user wanted symmetric ears ("use the original as a template, adjust if it looks good"). The left ear was bigger, so it was mirrored from the right (the side with room), with clean gaps cut above both.
  - Lettering satin: A-crossbars and K-arms now stop at the stroke they meet (T-junctions), and apex corners extend less, so there are no spikes.
- **"Antlers look weird" (2" tan).** At 2" the original tines were ~0.5 mm wide with gaps under 0.5 mm, so they sewed as blobs and merged into the state outline.
  - The fix was an **art edit**, not settings (`examples/oakdale/make_2in_art.py`): the antlers were redrawn as tapered strokes along the original paths. Beam 1.5 → 0.8 mm, tine 1.2 → 0.6 mm.
  - One antler was designed for the side with less room, then mirrored. The mirrored tips were clipped so they stop short of the outline.
  - User preference: the antlers grow **out of the ears**, with no slit.
  - Three prongs didn't fit: the right antler is boxed in by the state outline, and every arrangement either merged a prong into the outline or left a gap that pull compensation closes. A beam plus one long tine per side reads cleanly. **When there isn't room for a gap of at least ~1.1 mm in the art (about 0.7 mm sewn), remove a prong rather than squeeze it.**
  - Removing elements from the art (the geese here) renumbers regions. Remap `rNN` overrides by matching each region's area and position in `report.md`.
- When the user's phrasing is ambiguous ("they can come out of ears"), ask with 2–3 concrete readings before redrawing.
- **Bug found by the variants:** black letters on a light banner were *buried*. They shared the black thread with the outline, so they were sewn in the same early pass, before the banner. Fixed: `lettering` is always its own final pass, on top. The machine then asks for black twice; tell the user.
- Replacing user artwork is a design change. Do it when the user asks for better shapes, show the before/after close-up, and say plainly what was swapped.
- **Oakdale 3" hoodie** (`examples/oakdale/hoodie_3in.yaml`): the user asked if 1.5" was too small. It is (3–3.5" is standard), so a 3" version was added and the 1.5" kept as the minimal option.
  - At 76 mm, OAKDALE was re-set as white satin lettering (7 mm caps, 1.4 mm strokes). Traced ~6.5 mm knockout letters tend to fill in on fleece pile.
  - The banner frame (0.8 mm) was auto-typed as a running line and looked like a pencil outline. Forced it to `type: satin`. Don't add `thicken_mm` to a frame: shape edits turn it into fill.
  - Geese layout reused from the chest version, scaled ×0.8 (widths and `move_mm`).
  - Region ids for the geese happened to match the chest version. Hooks, text and slivers did not, so always remap from `regions.png`.
  - Result: 7,957 stitches, about 16 min, Fullness 1.8%. Strays were only the satin corner, the goose necks and the "K" crossing.
- Re-check `regions.png` whenever you change `px_per_mm`/size. Stale `rNN` overrides silently delete the wrong shape (a 1.5" run lost the whole lower outline this way).

## 6c. How the pipeline works (for fixing the code)
For each stage, the files involved and what it does:
- `preprocess` (`preprocess.py`): strips 1–3 px edge frame lines, crops to the design, resizes to `px_per_mm`, denoises.
- `quantize`: k-means in LAB, or an exact `palette`. Background = the main border colour.
- `regions`:
  - majority filter, then specks absorbed by their nearest neighbour;
  - polygons in mm;
  - stroke width and width variation measured from the medial axis.
- `planner` runs these steps in order:
  1. classify (run / satin / fill; satin only for even-width strokes ≤ `satin_max_width_mm`)
  2. lettering
  3. absorb
  4. edge healing after skips
  5. shape edits
  6. colour order
  7. overlap
  8. per-region stitches
  9. joining with hidden travel or trims
- `stitches/fill.py`: tatami.
  - Rows are split into gap-free sections, and row links follow the outline.
  - The underlay is an edge walk plus a sparse cross.
  - Travel between sections uses a visibility graph (`geom.Traveler`) that avoids finished stitching (`visible_length`).
- `stitches/satin.py`: medial-axis satin.
  - Branches are merged straight through junctions, split at corners over 50°, and trimmed at T-junctions.
  - Free ends are straightened.
  - Rungs are a0 b0 a1 b1; gap patches are filled underneath.
- `lettering.py`: single-stroke (Hershey) satin, or traced outline for big text.
- `export.py`: PES v6 via pyembroidery, centred, ties, long stitches split, duplicate points dropped.
- Everything downstream (previews, tiles, `report.py` Fullness and density, `strays.py`) reads the **written PES back**, so checks reflect what the machine sews.
- Tests: `tests/test_pipeline.py`. Add a regression test for every bug a review or sew-out finds.

## 7. Useful commands
```bash
embroider inspect some_file.pes -o out/inspect   # preview + stats for any PES/DST/JEF file
embroider init out/x/config.yaml -p photo -w 100   # starter config
python -m pytest -q                               # pipeline tests
```
