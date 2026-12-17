# Testing

## Automatic
`.venv/bin/python tests/test_render.py` (~2 min, needs `data/` from `setup_data.py`). Renders portrait/landscape series
(two in clipboard mode), checks page counts, 6 mm edge margin, B&W has no colour, trail pages, small scales.

## By hand (paper)
- **Clipboard mode, first print:** one sheet with trails. Print double-sided, flip-up (landscape: long edge, portrait:
  short edge). Clip at the top. Lift sheet 1 over the clip: its back (trails) must read upright, with sheet 2's front
  (legend, north diagram, romer at the bottom) below it.
- **Weather page:** render with the weather add-on online, then with the network off: the page must still print with
  'unavailable' boxes.
- **Saved maps (Pi):** render one map, check it appears under Saved maps; Weather update adds a 1-page PDF;
  Map update with unchanged data gives 'Map is up to date' + a weather PDF.
- **Scale check:** 1 km grid square = 100 mm at 1:10k, 40 mm at 1:25k, 20 mm at 1:50k.
