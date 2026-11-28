# Third-party notices

TypeOp bundles the following components in `libs/` and `fonts/`. They are
pure Python or font files and keep their own licenses.

| Component | Location | License | License text |
|---|---|---|---|
| [fontTools](https://github.com/fonttools/fonttools) 4.62.1 | `libs/fontTools/` | MIT | `libs/fontTools/LICENSE` |
| [Pyphen](https://github.com/Kozea/Pyphen) 0.17.2 with its hyphenation dictionaries | `libs/pyphen/` | GPL 2.0+ / LGPL 2.1+ / MPL 1.1 tri-license; TypeOp uses it under the MPL 1.1 or LGPL 2.1+. The dictionaries come from the LibreOffice/Hunspell projects; each carries its own license in its header or `README_hyph_*.txt` | `libs/pyphen/LICENSE`, `libs/pyphen/COPYING.MPL`, `libs/pyphen/COPYING.LGPL` |
| [earcut-python](https://github.com/joshuaskelly/earcut-python), a port of Mapbox earcut | `libs/earcut/` | ISC | `libs/earcut/LICENSE` |
| DejaVu fonts | `fonts/DejaVuSans*.ttf` | Bitstream Vera / DejaVu license | `fonts/LICENSE_DejaVu.txt` |
| Lora (variable) | `fonts/Lora-Variable.ttf` | SIL Open Font License 1.1 | `fonts/LICENSE_Lora.txt` |

Modifications: `libs/earcut/earcut.py` imports numpy lazily inside the 3D
helper functions instead of at module level. Pyphen and fontTools are
unmodified.
