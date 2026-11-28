# TypeOp

Procedural rich text for Modo, as a mesh operation. Write Markdown (or open a
`.md`, `.json` or `.docx` file), pick any system font, and get flat, solid or
curve text that stays live: change a word, a font or the frame width and the
geometry follows. Every letter carries weight maps and selection tags, so
falloffs, effectors and replicators can animate it letter by letter.

![Solid 3D text with a bold heading, italic and bold runs, set with TypeOp](docs/images/typeop_text.png)

## Features

- **Rich text** – bold, italic, headings and per-run material tags from a
  Markdown subset, or the WYSIWYG Rich Text Editor; system fonts by name.
- **Typesetting** – frame width with word wrap, left / centre / right and
  justified alignment, dictionary hyphenation in 84 languages, ligatures.
- **Output** – flat caps (ready for Modo's own Thicken / Bevel), solid quad
  walls, curves, or one point per letter as a replicator source.
- **Animation** – per-letter weight maps (character order, word, line,
  random), a built-in effector driven by a falloff or by time (type-on
  without keyframes), and stackable Text Modifiers with their own selectors
  and falloffs.
- **Variable fonts** – keyframe the weight axis, or let a falloff thicken the
  text letter by letter.
- **Text on a curve** – letters sit on a curve and run along it.
- **Glyph morphing** – text A becomes text B, by contour or SDF morphing.

## Requirements

- Modo 17.1 (Python 3.10); developed on macOS
- No extra installs: fontTools, Pyphen and earcut are bundled in `libs/`

## Installation

1. Download `TypeOp_0.42.0.lpk` from the
   [latest release](https://github.com/Hesekiel2517/TypeOp/releases/latest).
2. Drag the `.lpk` into the Modo viewport and confirm.
3. Restart Modo. The Event Log shows
   `[TypeOp] Server registered (typeop.richtext), engine: OK`.

## Quick start

1. Run `typeop.newRichText` (creates a mesh with the operator), or add it to
   any mesh with **Add Operator › Create › Rich Text**.
2. Type into the text field in the Properties panel. Without fonts of your
   own the bundled DejaVu family is used.
3. Set **Output** to Flat, Solid or Curves and adjust size, frame width and
   alignment.

**Fonts.** Each of the four font slots (regular, bold, italic, bold italic)
takes a file path or simply a font name such as `Helvetica` or
`Avenir Next Demi Bold`. The first lookup scans the system font folders and
caches the result. `typeop.fonts pattern:helv` lists matching names.

**Markdown subset.** `**bold**`, `*italic*`, `***both***`, `#` / `##` /
`###` headings, `{mat:Name}…{/mat}` for a material tag, an empty line for a
new paragraph. Text that starts with `{` is read as TypeOp JSON (the
editor's format).

**File mode.** Set *Source* to File, pick a `.md`, `.json` or `.docx` file
and press **Reload File** after editing it outside Modo.

## Animating text

| Weight map | Content |
|---|---|
| `TypeOp_CharOrder` | reading order, 0 → 1 |
| `TypeOp_WordIndex` | word index, 0 → 1 |
| `TypeOp_LineIndex` | line index, 0 → 1 |
| `TypeOp_Random` | stable random value per letter |
| `TypeOp_Activation` | the effector's activation, also usable in the Shader Tree |

All vertices of a letter share the same value, so deformers move letters
rigidly. Polygons also carry selection tags `TypeChar_####`,
`TypeWord_###` and `TypeLine_###`.

- **Effector:** in *Falloff* mode a falloff connected in the Schematic
  drives offset, rotation and scale per letter around its own pivot; in
  *Time* mode letters type on one after another without keyframes.
- **Text Modifiers:** *Add Text Modifier* creates a stackable modifier with a
  selector (characters, words or lines, from–to, random share), an
  activation (constant, time or its own falloff) and effects (offset,
  rotation, scale, variable-font weight, morph amount). Several modifiers
  add up.
- **Presets:** `typeop.presetTypeOn` builds a complete type-on,
  `typeop.presetWave` text with a falloff for a wave.
- **Curves:** connect a mesh with a curve to *Curve Input*; *Curve Offset*
  moves the text along it.
- **Morphing:** enter a target text and keyframe *Morph Amount* from 0 to 1.

## Good to know

- Errors from the engine or from files are logged with the prefix
  `[TypeOp]`; with broken input the last valid geometry stays.
- Each variable-font weight step is built once (about 0.5 s) and cached.

## Credits

Bundled: [fontTools](https://github.com/fonttools/fonttools) (MIT),
[Pyphen](https://github.com/Kozea/Pyphen) (MPL 1.1 / LGPL 2.1+) with the
LibreOffice hyphenation dictionaries,
[earcut-python](https://github.com/joshuaskelly/earcut-python) (ISC, a port
of Mapbox earcut), the DejaVu fonts and the Lora variable font (SIL OFL 1.1).
Details in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Thanks to the authors whose published work showed how to do things in Modo
(patterns and approaches, no code copied):

- **Steve Hill** – reaching and hardening edges from a mesh operation
  (`Harden()`, Quick Tube kit), the basis of Edge Crease.
- **Yoshiaki Tazaki** – looking up the subdivision edge map in
  [tazee/subdivide](https://github.com/tazee/subdivide) (Apache-2.0).
- **SchematicNerd** – walking the deformer graph in both directions.
- **Shawn Frueh, pythonMeshOp** – the editor window, curve input and
  time-evaluation patterns.
- The **HOHQMesh** quad mesher, whose boundary-layer principle the quad caps
  follow.
- Foundry's Modo SDK mesh-operation examples.

## License

MIT © 2026 Leonard Billeke. See [LICENSE](LICENSE).
Bundled third-party components keep their own licenses; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
