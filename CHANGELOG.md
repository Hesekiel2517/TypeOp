# Changelog

All notable changes to TypeOp are listed here, newest first.

## 0.42.0

- Fixed: `Placeholder When Empty` had no effect — an empty document crashed evaluation and the previous geometry was replayed.
- Fixed: `Tracking` only reached the last paragraph of multi-paragraph markdown text.
- Items created with an older kit version, or missing channel values, are now reported in the event log instead of failing silently.
- Added a Modo-free unit test suite for the meshop (`tests/test_meshop.py` with an SDK stub).

## 0.41.0

- New `Placeholder When Empty` channel (on by default). When off, an empty text channel produces no geometry instead of the sample text — useful for items driven from outside.
- Empty geometry is a valid state and does not resurrect the previous text.

## 0.40.0

- New `Block Rotation` modes for block transforms: Off, Fixed, Offset and Upright. Position always comes from the source matrix; only orientation is overridden.
- `Upright` keeps the facing direction but drops the roll, so curve-following labels read level again.
- New `Use Block Transforms` switch to ignore incoming matrices and let text flow normally.
- Camera billboarding is intentionally not supported; use points mode with a replicator instead.

## 0.39.0

- New `Transform Pivot` on the Text Modifier and Quick Effector: Character, Word, Line, Block or All. Groups now move as one rigid body around a shared pivot.
- `Selector Level` (which elements) and `Transform Pivot` (what moves as a unit) are independent controls.
- Group activation is the mean of its letters; random multipliers key on the group index.
- Character-level behaviour is unchanged and verified bit for bit.

## 0.38.0

- Block transforms: a JSON paragraph can carry a 4×4 `"transform"` matrix and is placed as a free-floating label in space.
- Anchor follows paragraph alignment; effectors, morph and scatter run in the label's local space before the transform.
- Invalid transform fields are dropped with an event-log message instead of breaking geometry. Text on a curve and block transforms are mutually exclusive.
- Enables labels from the companion IES/LMS Viz Kit. Known gap: the Rich Text Editor does not preserve transforms on Apply.

## 0.37.2

- New `Rim Edge Set` (Solid only, on by default): wall faces are tagged into a `TypeOp_Rim` pick set. Convert it to boundary edges and add Modo's Edge Weight meshop for a sharp silhouette under subdivision.

## 0.37.1

- Removed `Edge Crease` again after it continued to crash Modo. Use Rim Loops or the `TypeOp_Rim` set instead.

## 0.37.0

- Reintroduced `Edge Crease` (0–100%) using a different edge-access pattern. Requires quad caps and Solid.

## 0.36.2

- Fixed: the editor's paragraph "After" and "Line" spacing controls did not update the layout.
- Fixed: right-aligned and centred text without a frame now anchors at the origin instead of growing leftwards.

## 0.36.1

- The Rich Text Editor now draws paragraph spacing, matching the viewport layout.

## 0.36.0

- Fixed: lines after a paragraph size change rode up into the previous line. Each line now descends by its own height, matching the editor.
- The Bake Glyphs button was removed from the UI; the `typeop.bakeGlyphs` command remains available.

## 0.35.1

- Bake Glyphs restored with safer scene handling: no speculative item deletion, and the mesh behind the operator is found reliably.

## 0.35.0

- Bake Glyphs removed because it could freeze Modo.
- `TypeOp_Index` item map and points mode remain; the replicator setup can be done manually.

## 0.34.4

- Bake Glyphs: fixed finding the mesh that hosts the operator, and channels are now set without changing the selection (which caused a modal freeze).
- Rebaking replaces previous prototypes instead of stacking them.

## 0.34.3

- Bake Glyphs: fixed the replicator link error and a freeze caused by a modal dialog. A failed bake now aborts and cleans up.

## 0.34.2

- Bake Glyphs: the replicator particle source is now connected correctly.
- Prototypes are placed in a hidden `Prototypes_Geo` folder; deletes run without confirmation dialogs.

## 0.34.1

- `TypeOp_Index` is now a proper item map (`pitm`) carrying band-centre fractions, so replicators pick prototypes in the right order.
- Bake Glyphs builds a real Groups-list group with an explicit item order and centres prototype pivots.
- Fixed leftover empty meshes after baking.

## 0.32.2

- Fixed `typeop.newRichText` (one-click setup), which used a non-existent command.
- Fixed setting the output mode from commands.

## 0.32.1

- Removed `Edge Crease` after further crashes. Use Rim Loops in the meantime.

## 0.32.0

- `Edge Crease` (0–100%) moved back into the main TypeOp operator; the separate Rim Crease operator was removed.
- Fixed repeated creation of the subdivision weight map on every evaluation.

## 0.31.2

- Fixed: the Rim Crease operator was missing from the 0.31.1 package.

## 0.31.1

- Fixed: the Rim Crease operator could not be created from the mesh operations list.
- Fixed channel-setting syntax in Bake Glyphs.

## 0.31.0

- New `TypeOp Rim Crease` mesh operation, placed after TypeOp, that detects the letter rim geometrically and writes a subdivision weight (`Crease Weight`, 0–100%).

## 0.30.2

- Removed `Edge Crease` after it crashed Modo. Use Rim Loops as support loops instead.

## 0.30.1

- New `typeop.bakeGlyphs` command: creates one prototype mesh per unique character, grouped for use with a replicator driven by `TypeOp_Index`.
- Prototypes inherit the source look and are baked solid; `TypeOp_Index` now keys on characters.

## 0.30.0

- New `TypeOp_Index` map in points mode: each particle carries the index of its glyph, in a stable sorted order of unique characters.
- In points mode, scatter now moves particles directly and writes `TypeOp_Rotate` / `TypeOp_Scale` instead of a morph map.

## 0.29.3

- `Edge Crease` reintroduced using a Subdivision Weight map, with defensive error handling.

## 0.29.2

- Removed `Edge Crease` because it crashed Modo.
- Removed channel enable filters that greyed out the wrong controls.
- New `Smoothing` channel (0 = off, default 8); the letter outline never moves.

## 0.29.1

- Fixed: in Solid mode, point maps (scatter morph, index maps, falloff, activation) were assigned to the wrong points, tearing the mesh under scatter.
- Performance: warm evaluation roughly 3× faster, cold evaluation about 30% faster, with unchanged quad quality.

## 0.29.0

- New `Edge Crease` channel for sharp rims under subdivision without extra geometry.
- `Rim Loops` now has a control in the properties panel.
- Subdivision reduced to Polygons / Catmull-Clark; quad-only options are greyed out on other cap types.
- `Cap Topology` options renamed to Triangles / Quads / N-gon.

## 0.28.4

- New smoothing step: boundary nodes slide along the contour and interior nodes are relaxed, giving clean Catmull-Clark results on round letters.
- New `Subdivision` option directly on the operator.

## 0.28.3

- All-quad caps: stitching now succeeds on every glyph tested, so `Force Quads` is no longer needed.
- Grid offset search reduces polygon count by roughly 40%.
- Rim Loops rebuilt on the stitched boundary layer.

## 0.28.2

- Quad meshing rebuilt around a stitched quad boundary layer; solids are now watertight.
- Adaptive cell size per glyph, so thin and diagonal strokes still get quads.
- New N-gon caps, `Triangle Density` for even triangle caps, and `Curve Type` (polylines by default).

## 0.28.1

- The operator browser entry is now "TypeOp Rich Text", so searching for "text" or "rich" finds it. Existing scenes load unchanged.

## 0.28.0

- New Rim Loops: 0–3 contour-parallel quad rings around each silhouette for clean SubD edge loops (quad caps only).
- Fixed fan artefacts in round glyphs caused by missed pinch cases in the grid.
- Morph targets can be formatted JSON documents, morphing font, style and size; new "Morph target" mode in the Rich Text Editor.
- Text Modifiers now start neutral (`modOffsetY` default 0).

## 0.27.0

- Per-axis scale in percent (Scale X/Y/Z) on effector and modifier; with Scale Reflows Text, Y acts as font size.
- New Randomize on the Text Modifier: seed-stable per-letter, per-component variation of offset, rotation and scale.

## 0.26.0

- Internal item type renamed to `typeop.TypeOp` so the operator browser search matches its name.
- Points mode writes a per-point `size` weight map for replicators.

## 0.25.2

- Hotfix: internal item type restored to a namespaced name so the operator appears in the mesh operation browser again. Scenes saved with 0.25.0 do not load the operator.

## 0.25.1

- Text Modifier groups (Selector, Activation, Effect) start expanded again.

## 0.25.0

- Internal item type renamed so the operator browser finds it by name. Scenes with the old item type no longer load the operator.
- Setup command names the mesh "TypeOp"; remaining German UI strings translated.

## 0.24.0

- All dropdown tokens, the default text and event-log messages are now English. Dropdown values in scenes from 0.23.0 and earlier are lost on load.

## 0.23.0

- Item type shown as "TypeOp" in the UI, with new icons for the operator and the Text Modifier.
- Text Modifiers no longer draw a locator in the viewport.

## 0.22.0

- New Tracking effect on the Quick Effector and Text Modifier: adds spacing after affected characters and reflows the line.
- UI fully translated to English; property groups except "Text" start collapsed; "Output" and "Topology" merged.

## 0.21.0

- Morphing moved into the Text Modifier: each modifier can have its own target text and falloff.
- Morphing, Variable Font and Scatter groups start collapsed.

## 0.20.0

- New Scale Reflows Text option: effector and modifier scale act as font size, and neighbours on the same line move along.

## 0.19.0

- Performance: warm evaluation about 7× faster on large texts.
- Ligatures (fi, fl, ffi, ffl) via OpenType `liga`, treated as one character.
- Text flow across multiple frames (column layout) with `frameHeight` and frame advance.
- Editor: material colour tags and font previews in the family list.

## 0.18.0

- Editor: per-paragraph line spacing and space-after.
- Built-in effector renamed "Quick Effector", moved to the end of the panel and collapsed by default.

## 0.17.0

- Text on curve: curve index and one curve per line; effector space World/Curve.
- True 3D X/Y rotation for effector and modifier, including Solid mode.
- Several morphing fixes.

## 0.16.0

- Points output mode: one pivot point per letter with all weight maps, for replicator workflows.
- `.docx` import (paragraphs, bold/italic, size, font family, alignment).

## 0.15.0

- Text Modifier effects for variable-font weight and morph amount, added before tessellation.
- Seed-stable random selector (`modRandom` / `modSeed`).

## 0.14.0

- Per-modifier falloff: each Text Modifier has its own Falloff input in the schematic and a "falloff" activation mode.
- Falloffs are sampled where letters actually sit, after curve placement.

## 0.13.1

- Fixed a Rich Text Editor crash on open.
- Text Modifier properties now display correctly.
- Fonts group simplified: Bold/Italic/Bold-Italic as dropdowns only.

## 0.13.0

- Fixed curve input and Text Modifier item creation.
- Editor: separate font family and style dropdowns showing installed variants; Italic/Oblique treated as synonyms.
- Editor: per-paragraph alignment (left, centre, right, justify).

## 0.12.1

- On/off channels are real checkboxes and mode channels real dropdowns with readable entries. Older scenes load compatibly.

## 0.12.0

- New Text Modifier item: a stackable effector with Selector, Activation and Effect sections, added with `typeop.addModifier`.
- Editor opens reliably as its own window; toolbar follows the cursor; Ctrl+B / Ctrl+I shortcuts and dark styling.

## 0.11.0

- Justified alignment distributes remaining width across word gaps.
- Dictionary-based hyphenation (bundled Pyphen, 84 languages); hyphenated words keep a single word index.

## 0.10.0

- Glyph morphing: contour morphing for matching shapes and SDF morphing for topology changes (holes can appear or merge), in pure Python.
- Channels for target text, animatable morph amount, falloff/time-driven morph waves, method and resolution.

## 0.9.0

- Text on curve: placement by arc length, rotation along the tangent, animatable curve offset.
- Effector space "Curve": effector and modifiers act relative to the path.
- True 3D X/Y rotations for effector and modifier.
- Morphing fixes: SDF crash and contour morphing with mismatched ring counts.

## 0.8.0

- Variable fonts: animatable weight and width axes, plus a per-letter weight wave driven by falloff or time.
- Bundled demo variable font (Lora, OFL).

## 0.7.0

- Rich Text Editor: WYSIWYG editing with font families, size factor, bold/italic and material tags; Load/Apply/Live with clean undo.
- JSON schema extended with size factors and font names.
- Preset commands `typeop.presetTypeOn` and `typeop.presetWave`.

## 0.6.0

- Text effector: per-letter activation from a falloff or time (type-on with start, duration, stagger, easing, invert) drives offset, rotation and scale.
- Activation written as the `TypeOp_Activation` weight map for shading; scrubbing- and render-safe.

## 0.5.2

- Fixed falloff sampling call signature.

## 0.5.1

- Fixed: connecting a falloff now takes effect and the `TypeOp_Falloff` weight map follows it live.

## 0.5.0

- Fixed grid cap artefacts on letters such as y, v, A, W; failing groups fall back to triangle caps.
- The Falloff Input is now visible on the node in the schematic.

## 0.4.0

- Scatter morph map `TypeOp_Scatter`: rigid per-letter offset, rotation and scale with a seed.
- Falloff input: connected falloffs are sampled per letter and baked into `TypeOp_Falloff`.

## 0.3.0

- Grid caps (quad topology) with grid density and Force Quads options; per-glyph fallback to triangle caps.

## 0.2.1

- Fixed: the `TypeOp_` weight maps are now written.
- Font dropdowns listing all system fonts.

## 0.2.0

- System fonts by name, with `.ttc` support, a cached font index and the `typeop.fonts` command.
- Removed a numpy dependency that could clash with other kits.
- Restored GPOS kerning.

## 0.1.4

- Verified on Modo 17.1; corrected kit configuration and added a presets path alias.

## 0.1.3

- Fixed the operator's placement in the Add Operator browser; standard name/enable header in the properties panel.

## 0.1.2

- Installable LPK package (drag and drop into Modo); tooltips on all panel buttons.

## 0.1.1

- First-run fixes: channel value fields now appear in the properties panel; config texts made ASCII-safe.

## 0.1.0

- Initial release.
