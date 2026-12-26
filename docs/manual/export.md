# Export

*More › Finish › Export Ready* exports the selection with the right settings for the target:

| Preset | Target |
|---|---|
| **GLB Web/Godot** | glTF binary, Y up, applied modifiers |
| **FBX Unity** | Unity axes and scale |
| **FBX Unreal** | Unreal axes, smoothing groups |
| **STL 3D Print** | Millimeters, applied modifiers, one closed mesh |
| **OBJ** | Universal |
| **USD Cage (film)** / **Alembic Cage** | The cage with creases, for Sub-D in film pipelines |

Exports go to `<blend folder>/export` when the file is saved, otherwise to *Documents/Mako Mesh Exports*.

## UV & Bake

*Auto UV*, *Smart UV*, *Box UV*, *UV Checker*, *Bake to Low* (select the high parts, then the low part), *Studio Light*.

## How to…

**Send a part to Unreal.** Select › *Check Mesh* (fix what it flags) › *FBX Unreal*.

**Print a part.** *Scale Check* › *Check Mesh* (open borders and self-intersections matter) › *STL 3D Print*.
