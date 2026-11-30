# Stitch-out log

Real test stitch-outs are the ground truth. After each one, add an entry. Repeated
problems should turn into changes to presets or defaults.

| date | design | fabric / stabilizer | config highlights | result | follow-up |
|---|---|---|---|---|---|
| _example_ | flower 80mm | cotton twill / tear-away | cartoon preset, density 0.4 | slight gap between pink and black outline | pull_comp_mm 0.25 -> 0.35 for cartoons |
| 2026-11-30 | Oakdale chest 95 mm (v1) | light woven (shirt-weight), stabiliser unknown | knit, density 0.38, satin 0.36, 3.0 mm, underlay auto, no overlap | fabric visible through red fill and gray banner (underlay crosshatch showing); gap between banner and deer/outline; slightly wavy outline; 5 small geese sewn as blobs; letters and frame readable | thread_width_mm calibrated to 0.30 (renderer had assumed 0.42); defaults fill 0.32 / satin spacing 0.40; overlap_mm 0.4; small-silhouette rule; kept 2 geese at 1.3x; satin stitch order fixed. v2 = examples/oakdale/oakdale_chest.pes, plus a 1.5" hoodie version |
