# pes-studio

Image -> PES embroidery for Brother / Baby Lock machines. For any digitizing request, use the `embroider` skill (`.claude/skills/embroider/SKILL.md`).

- Pipeline code: `embroider/` (preprocess -> quantize -> regions -> planner/stitches -> export -> render/report).
- Never edit stitches or PES files by hand. Change config/presets, or fix the generator code.
- Run `python -m pytest -q` after changing pipeline code, and re-check `examples/` previews visually.
- Put outputs in `out/` (gitignored).
