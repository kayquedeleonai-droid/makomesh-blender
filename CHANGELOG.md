# Mako Mesh: what each version added

The newest version is on top. The first line of each section (after the version) is the note the update banner shows in Blender.

## 0.98.1

- Fixed: **Radial Array** on a cutter, around the part that it cuts, made no holes at all. Now every copy cuts. In a file where this happened, select the cutter and run Radial Array once more.

## 0.98.0

- **Mark Crease** has a **Softness**: the edge it holds becomes a clean round with the radius you set, live, and your mesh gets no extra edges. The flat faces beside it stay flat under a Subdivision. Crease Sets have it too.
- Fixed: **Bevel** stopped growing at loops that only cross a flat face. They make way now. When a short edge does hold it back, the balloon shows the size it got, and **Limit** lets you choose.
- Fixed: **applying location, rotation or scale** is its own History step (Apply Scale, for example). Changing an earlier step after it no longer deforms the part, and Mako's Apply Scale keeps the History.

## 0.97.0

- **Timelapse** (new, Display tab): **Record Timelapse** takes a picture after each action, when you pause, with a camera of its own that turns slowly around the part. Your view and your file are not touched, and what you undo leaves the video.
- **Make Video** turns the pictures into an MP4 in the background, with the name of each tool and a final turn of the finished part.
- **Timelapse Settings:** turntable or your own view, 720p or 1080p, how long a picture takes on your computer, and deleting the pictures.

## 0.96.1

- **Every tool shows what it does.** Hold the mouse over a button: 82 buttons that only had text now have an animation too, among them Plating, Face Grid, Radial Array, Hinge, Stencils, the functional parts, the exports and the themes. Panel Line, Curve to Panel, Boolean Cleanup and Clean Bevel have new ones that are easier to read.
- Fixed: **Radial Array** could pick the wrong axis when the object in the middle is a Lathe part about as wide as it is long.
- Fixed: **Edge Kit** on edges that meet put two details over each other in the corner, and the face around them showed broken.

## 0.96.0

- **Plating** (new, Hard S): the faces you select become a skin of panels that follows their outline, with shifted rows, deeper panels, hatches, slots and bolts. It is one cut and one History step, and every value can be changed there.
- **Radial Array** (new, Hard S): select a part, click the object in the middle, and the copies go around its origin. It stays live and follows the middle. **Curve Array** is beside it now.
- **Hinge** (new, Hard S): doors, covers and flaps turn about an edge or a pin, with one **Open** value that can be animated.
- **Functional parts** (new, Create): hinge, latch, handle, piston, fuel cap, wheel, grille, nav light, seat, control stick and console, each with its own sizes.
- **Your own stencils:** draw with Face Grid and press **K**, or use **Save as Stencil**. They stand under **Mine** in every file.
- **Stencils around and mirrored:** **R** and **V** while you place one, or **Around** and **Mirror** later in its step.
- 15 **Damage** stencils: scratches, cracks, dents, chips and broken spots.
- **Bake Final** (new): one clean, closed mesh of the selected parts, with the edge where they meet rounded if you like. The originals are kept.
- **Lathe · Ready for Details:** a turned part with crisp corners whose faces can be picked for panels after Apply All.
- Fixed: **Shift+D** on a part with cuts. The copy now gets cutters, panel lines and bolts of its own. Before, both parts shared them and the copy lost its cuts.
- Fixed: materials given to faces after the cuts are kept when the History rebuilds the part, and the walls of a cut take the material of the face they are cut into.
- Fixed: **Around** with many copies and round corners could break the part.
- Fixed: dark spots on the mirrored side of curved parts with cuts and Symmetry.
- Fixed: a hole stencil on a full cylinder or ball now goes straight through.
- Fixed: a Panel cut with a drawn shape came out empty, and changing a stencil for another shape sometimes did nothing.

## 0.95.0

- **Face Grid on curved surfaces.** On anything turned around an axis (cylinders, cones, balls, domes, also tilted or only a part of the turn) the grid rolls around it with whole cells. On other curved surfaces it lies on the part around the mouse.
- What you draw follows the curve: pockets with an even depth, raised pieces with a top that bends along, belts all the way round, notches at the rim, windows through the wall of a tube.
- **R** repeats the drawing around the part and the arrow keys change how many. **Around** in the History works too.
- **Triangles and other polygons** (new to draw with): drag from the middle to a corner. **P** changes between triangle, diamond, pentagon, hexagon and octagon. On the round grid they point in or out.
- New values of a **Grid Cut**, in its balloon and its step: **Contact** rounds the edge where a raised piece meets the part, **Taper** makes its far end smaller or larger, **Twist** turns it, **Tilt** slants the top or makes the floor a ramp.
- Fixed: after a tool ended with an error, new cuts and stencils could stay out of the History until Blender was restarted, so their values did nothing.
- Fixed: the check mark of a balloon also lets go of a picked step, and a modifier without values no longer shows those of another step.
- A click on the panel or a balloon while you place stencils, draw on the grid or draw a panel line finishes the tool instead of drawing behind it.

## 0.94.0

- **Parts with many cuts are much lighter.** Moving, turning or scaling a part no longer makes its cuts again, so it is instant however many there are.
- Stencils that do not touch each other are now cut in one go. On a part with twelve detailed stencils an edit takes about a third of the time.
- There is nothing to switch on: it settles by itself when you stop for a moment. Every cut keeps its own step, cutter and values.
- Turning a part no longer changes the result of a cut by a rounding error (a large hole could get a wall inside).
- A raised stencil on a sheet no longer gets a small hole when another cut comes after it.

## 0.93.1

- Copies around a middle that touch or overlap are cut cleanly. Before, some counts erased the part.
- A cut that fails is made again with a safer method by itself, so a part or a sheet with many cuts stays whole. Delete History never bakes an empty part.
- **Face Grid:** a flat face with a rounded rim counts as flat again (whole cells, round grid), and a shallow recess near such a rim no longer goes through.
- **Raised stencils** stand on the part: no more floating pieces.
- **Panel Line:** points behind the part are no longer picked, so a line can be drawn all the way round.
- **Delete History** is much faster on parts with many cuts.

## 0.93.0

- **Face Grid, round grid:** press **R** for slices and rings around the middle of the face, or around a round hole beside the mouse. What you draw comes round: holes, pockets, triangles, teeth, notches in the rim. The arrow keys change how many, and **Around** does it later in the History. Drag all the way round for a full ring.
- Corners cut flat or rounded now work on arcs too.
- **Panel Line, Rivet Line and Hatch** are cut while you draw. Lines start with small soft corners and round ends, and a tight bend no longer leaves broken geometry.
- Panel lines run over hard edges of the part without breaking off.
- **Seam Line** (new): a hairline gap, like two plates side by side. The line's balloon now has Width, Depth, Corners, Edge and Shape.
- **Edit Line Points** (new): open a line again and drag its points on the part, put points in, take them out. Ctrl+Wheel changes the corner radius.

## 0.92.1

- **Delete History** bakes everything you see into the mesh: steps, cuts, stencils and modifiers. Before, the cuts stayed live and came back as steps. Hidden modifiers, rigs and simulations are kept. **Bake up to Here** does the same for the cuts up to that step.
- **Face Grid:** **I** turns a drawing in or out. Round walls shade clean where edges of the part run under them.
- The panel no longer blinks when you confirm a balloon with the check mark.

## 0.92.0

- **Face Grid** (new, in Hard S): a grid lies on the face under the mouse, turned the way the face runs, with whole cells from edge to edge. Change the number of cells, turn it, line it up with an edge, or use a fixed size.
- Draw on it with **cells, lines and circles**. Touching shapes become one. Drag a corner of a line to round it, or point at any corner and press C.
- **Blue is solid, red is a hole.** Put red shapes inside blue ones and they stay open.
- **Push and pull:** grab the drawing and push it in to cut or pull it out to raise it. Past the back it goes through. Or type the depth.
- Symmetry, drawings that become a part of their own, and cuts at a border that leave no thin skin.
- Every drawing is one step of the History with its type, depth, corners, edge and tone. **Edit Grid Drawing** opens it again with all its shapes.

## 0.91.1

- Every value of stencils, patterns and panel lines checked one by one. **Edge** now works on Markings, and **Hole Size** only shows on patterns that use it.
- Changing the **Tone** no longer rebuilds the cut.
- On heavy patterns the final cut waits a little longer while you pause in the middle of a drag.

## 0.91.0

- **Stencils is one tool now.** Detail Stamp and the Stencil Library are together: a window with every picture by family, click one and place it.
- **Sunk, Raised or Hole** for every stencil and pattern, in the window, while placing (I inverts, M cycles) and later in the History step.
- **Edge: Round, Flat or Sharp.** Flat is a crisp, machined bevel. New stencils start with a finer edge.
- **Clean on sheets.** On a part without thickness, sunk stencils now have their floor, and holes have a clean rim; Depth sets how thick that rim is.
- **Pattern Fill opens the pictures**, so every pattern is one click away. Its step has Hole Size and Across.
- **Sliders answer at once.** Depth, edge and size change while you drag, with a light version; the final one comes when you let go.
- **Panel Line, Rivet Line and Hatch rebuilt.** They no longer rebuild themselves over and over, a straight line stays two points, and the crease has fine rounded lips and proper corners. Rivet Line is a row of rivets without a groove, evenly spaced. Hatch is a deep, clean gap around a panel, on flat and curved parts.
- Hatches made before this version are converted when you change one of their settings.

## 0.90.0

- **Detail Stamp is much faster.** While you move, the stencil is a light version; it becomes the final one when the mouse rests or when you click. Only the area around the mouse is cut, so the speed no longer depends on how many stencils the part already has.
- **Lighter stencils**: about half the faces on average, with the same smooth look. The whole part recalculates faster too.
- Moving a stencil and pressing Esc leaves it exactly where it was.
- Fixed: the message after a pattern said "shapes" for a single one.

## 0.89.0

- **Stencils**: 212 details you place on the part, 125 of them new: triangles, armor panels, tech symbols, screws and bolts, pipes and hoses, connectors, hinges and pistons, vents, and wear. They are smooth, real geometry, and they sit on flat faces, cylinders and spheres.
- **Stencil Library** (new): the pictures of every stencil by family. Click one and place it. Tab opens it from Detail Stamp.
- **Detail Stamp** cuts live under the mouse: hold S for how deep it sinks, hold B for its bevel, W / X for another family. Run it with a stencil selected to pick it up and put it somewhere else.
- **Cuts and stencils are History steps**: change their depth, bevel, size or tone there, turn them off, move them or delete them. In Mesh makes the cut at its place in the History, so later steps can work on it.
- **Round Cut** (new): round the edges of one cut, as much or as little as you want.
- **Bevel corners**: three ways for a bevel to meet at a corner: even, one direction running through, or cut.
- **Light, Mid and Dark Tone** (new): three neutral paints for hard surface, for the part or only for the inside of a stencil.
- **Edge Kit and Auto Panels** (new, first version): screws, pins or slots along the selected edges, and a face divided into panels.
- **Creases** have their own family in Hard S.
- Flat floors and plates of stencils shade flat, without a grey gradient. Shading helpers no longer show as rows in the History.

## 0.88.0

- **Hard S replaces Finish**, right after Edit: every tool of Finish, plus everything for hard-surface detail. Panel Line, Rivet Line, Hatch and Curve to Panel moved here from Cuts.
- **Detail Stamp** (new): point at the part and click to place a detail exactly there: triangles, vents, screws, hatches, connectors. Wheel = size, Shift+wheel = turn, A / D = other shape, M = hole / recess / relief, C = edge, Ctrl = middle of the face. Every stamp is a live cut.
- **Pattern Fill** has a tile now (in 0.86 and 0.87 it was missing from the panel) and was rebuilt: 87 shapes with pictures, cells sized to the face instead of fixed sizes, sharp / chamfered / round edges, fill / single / radial / mirror, and grooves that leave their middle standing (screw heads, hatches). Select its cutter and run it again to change it.
- **Surface Grip** (new): 20 fine surfaces as a material, with no geometry: knurling, carbon fibre, meshes, tread plate, brushed and cast metal, panel lines, micro vents. Real scale, no stretch on cylinders.
- **Live cuts show in Edit Mode**: Blender hides Boolean cuts there, so what you modeled in the area of a cut seemed to vanish when you left Edit Mode. Light parts show them by themselves; Cuts in Edit (Cuts tab) turns it on or off.
- **Hand edits on a live primitive are kept**: changing a size after extruding by hand rebuilt the primitive and lost the extrude.
- **Smart Inset**: straight or round corners (R), and Keep Shape (K) stops before a narrow part of the selection closes.
- **All Cutters** shows or hides every cutter in the scene.
- **Seam Bevel on mirrored parts** no longer loses the cut. Removing one panel line no longer removes others with a similar name.
- Icons of tools that can't run now keep their tab's color, dimmed, instead of grey. Section X / Y / Z and the two FBX presets have their own icons.

## 0.87.0

- **Hard-surface edits no longer stick to a live surface by default**: "Live for All Tools" (the retopology aid that keeps edited vertices on a Make Live surface) was on by default. With a Make Live surface set, that pulled newly extruded or cut geometry down onto the surface — a hard-surface extrude could collapse onto it. It is now **off by default**; turn it on when you actually want retopology sticking. Hard-surface extrudes and cuts now stay where you put them.

## 0.86.0

- **Pattern Fill**: a new tool in the Cuts section (Patterns). Select a face (or faces) and fill the region with a repeating pattern — **dots, hex, honeycomb, squares or slots** — as **through holes, shallow recesses (markings), or raised relief**. It's a live cut, so it stays editable and works with Apply Cuts, Toggle Cutters and Seam Bevel, and it adds geometry only inside the region — no edge loops run across the rest of the model. Options for cell size, gap, depth, margin and rotation, plus a Conform switch to press the pattern onto a curved surface.

## 0.85.0

- **Bevel width — fine control at any size**: dragging to set a bevel's width used to scale with the whole object's bounding box, so after many extrudes a small part gave a drag step too coarse to make a small bevel. The drag is now proportional to the current width and independent of the part's overall size, so the feel is the same whether the bevel is tiny or large and whatever the object's dimensions.
- **Apply Cuts — clean topology by default**: Apply Cuts now has a **Clean up topology** option (on by default). It merges the coplanar splits a boolean leaves behind — flat faces become clean n-gons instead of shards — and welds seams, fixes slivers and normals. It's a design-first tidy, not production retopology; turn it off to keep the raw boolean result.

## 0.84.0

- **Vent — a clean mesh**: the Vent primitive no longer leaves duplicate vertices where its frame boxes meet (72→64 vertices, same 54 faces, same shape). It welds coincident corners on build, so it's clean for subdivision, booleans and export like the other primitives.
- **Fire & Smoke — honest by default**: the Fire & Smoke tiles in the Simulation section now sit behind a new add-on preference, **off by default**. Fire and smoke need a Blender build whose fluid simulation bakes correctly; rather than show tiles that might not work on every machine, Mako keeps them hidden until you turn on **Fire & Smoke (needs working fluid simulation)** in the add-on preferences. The rest of the Simulation section (Rigid, Cloth, Force, Particles, Fracture…) is unchanged.

## 0.83.1

- **Docking fix**: the blue dock-preview outline now matches the panel's box exactly and no longer drifts, overhangs or shifts on its own while you drag near a left or right edge. The glide animation that caused it on real GPUs is gone — the outline snaps crisply to where the panel will dock, on both sides and at any drop height.

## 0.83.0

- **SDF Blend — lighter by default**: a new blend starts light (its voxel and blend radius follow the parts' size), so it updates in a fraction of a second; lower **Voxel Size** in SDF Blend Settings for finer detail. Existing blends keep their own settings, and Blend Union › Soft is unchanged.
- **Bake to Quads**: turn an SDF blend into clean all-quad topology that keeps the form (retopology, then shrinkwrapped back onto the blend). In its redo panel (F9): **Detail** (about how many quads), **Keep Sharp**, **Symmetry**, **Smooth** and **Keep Original** (on: the blend and its parts stay hidden, **Back to Design** brings them back; off: the blend itself becomes the quad mesh, a History step when it has a History). Reachable from the N-panel, the clay panel and the Mako panel (Create › SDF Blend).
- **Docking**: the blue dock preview outline now hugs the panel exactly on the left and right edges, at any drop height — it no longer drifts a step ahead of the fill while gliding up or down.

## 0.82.0

- **Create — shapes you can change**: Rectangle, Polygon, Circle, Ellipse, N-gon, Star, Arc, Line, Helix and Freehand all have Adjust Last Operation (F9): Height, Height Cuts, Subdivision, Caps, Segments / Sides, Side Points, plus Points (Freehand), Turns / Height (Helix), Closed / Sweep (Arc). The drawn shape stays the part's procedural base in the History: change it later and the part rebuilds. **Edit Shape** (right-click the History's Base) moves, adds or removes points. The mouse wheel changes sides / segments while drawing.
- **Close snap**: Line, Polygon and Freehand snap to the first point (it grows, in blue) and close cleanly; Arc snaps to a full circle near 360°.
- **Freehand booleans**: Shift + stroke adds, Ctrl + stroke subtracts (+ / − at the cursor) — closed result, no overlapping faces, a *Freehand Combine* History step.
- **Rivet**: Segments and Rings; tall rivets get rings in proportion.
- **Handles**: the size arrows on parts are off by default (Preferences › Size Handles on Parts, X red / Y green / Z blue). The orange step handle (extrude, inset, hole, panel line depth) no longer vanishes when clicked: drag it to change the value, Esc cancels.
- **Create**: the Extras row (Donut, Egg, Shape Cut) and Finalize Shape left the panel — Cuts › Draw Cutter cuts shapes, the History's Bake up to Here makes a plain mesh.
- **Right-click ring**: in Edit Mode a row of next-step tools for the selection (faces: Extrude · Inset · Hole; a hole's border: Grid Fill · Fill; two loops: Bridge; edges: Bevel · Extrude · Subdivide; vertices: Merge at Center · Connect · Vertex Bevel). Redrawn with true anti-aliasing and a soft shadow.
- **SDF Blend**: a coarse, fluid preview while you move a part or drag a setting, full quality once you let go (Preview while moving / Preview Detail). Render, export, save and Apply always use full quality.
- **Edge Cutter**: no near-duplicate points on rotated or stretched parts. **Quick Bridge** with one loop cancels with a message instead of an empty step. **Smart Inset** replays 1.4–1.6× faster with identical results.
- **After an update** only the big What's new card shows (no second small card in the panel).

## 0.81.3

- **Update**: Update Now on the panel's update card installs right away; Blender's extra "Update Mako?" popup no longer comes as a third question (it still asks once when the update is started from elsewhere).
- **Clear Fillet** puts the corner's shading back as it was (a flat cube comes back flat).
- **Sweep** works with a profile curve that has a bevel, extrude or fill (it turns the profile's own bevel off and says so); the profile stays live.
- **Emboss Logo** without a click goes on the face toward the view when the 3D cursor is inside the part; F9 after a click keeps the clicked spot.
- **Weld Square** has crisp corners and caps, so it reads different from Smooth.

## 0.81.2

- **Scatter › Vertex Group** follows the weights as they are now (painted after the scatter too), also after History rebuilds that change the topology.
- **Scatter › Paint**: Esc undoes the painting session (and removes a scatter it created); a click without dragging paints; Ctrl+drag before painting no longer sends the stroke to Fill; the brush circle shows only in the view you paint in; no empty undo steps.
- **Tooltips**: real clips for Emboss Logo, Clear Fillet and Sweep › My Profile; Sharpen, Quick Finish, Weld, Blend Detail and Panel Line clips are framed close so the effect reads (240 tools with their own clip).
- **Panel**: a long one-word tool name breaks on two lines with a hyphen instead of being cut ("Circu-larize"); turning the add-on off and on no longer leaves sidebar panels empty.
- Checked on Blender 4.5 LTS (the minimum): the add-on registers and the Scatter, History and live-update tests pass.

## 0.81.1

- **Update notice**: while Blender stays open, Mako checks for a new release every hour (with "Check for Updates at Startup" on and Blender's online access allowed) and shows it in the panel, once per version — no click needed.
- **Dock at any height**: drag the panel to the left or right edge lower down; the blue preview glides to that height and the panel docks there.
- **Header**: a click on the fin or the MAKO Mesh wordmark opens About; pressing there and dragging moves the panel instead.
- **What's new** shows the MAKO Mesh fin and wordmark with the version on top.

## 0.81.0

- **Tabs**: Create · Edit · Curves · Cuts · Finish · Retopo, then Measure · Scatter · Deform · Display · Library · Align — two rows of six, lined up in columns, each in its colour.
- **Scatter** (new tab, where Origin was): Fill, Paint, Erase, Along Edges, On Points, Face Centers; looks Rocks, Grass, Debris, Bolts; Use Selected, Mix (weighted sources, My Kits), Avoid; Rules (slope, edge fade, clumps, follow surface, display). Every scatter is a History step; Realize makes real objects. 100k copies stay light.
- **Align** (new tab): X / Y / Z Min · Mid · Max to the active part, Stack, Match Rotation, Face to Face; World: Center X / Y / Z, Center, To World Origin, Drop to Floor; Distribute; Place: Attach, Blend Detail, Orient to Face, Part to Cursor, Straighten Up. In Edit Mode the align tiles line points up as a History step.
- **History**: copy and paste steps between parts (Ctrl+C / Ctrl+V over the card); shared steps (Paste Linked, "Shared by N parts · Unlink"); recipes (save steps, apply them to other parts, import / export); a timeline strip that plays the part being built (MP4 export on right-click); a per-step cache — going back to a value or turning a step on again is instant; dragging a step on a heavy part previews only up to it.
- **Tooltips**: 237 tools show a short clip of the real tool for that exact option; every control has a short, accurate description.
- **Source**: every file carries the Mako Mesh header (copyright Kayque Deleon, GPL-3.0-or-later); old names, version notes and unused code removed; the manifest names the maintainer.
- Manual and Take the Tour updated: a Scatter page, the Align tab, the new History features, a tour card per tab.

## 0.80.0

- **Take the Tour, rewritten**: 20 cards — Welcome, the header, the Pivot card (two cards), favorites 1–8 and Favorite sets, one card per tab saying what it's for and its families and main buttons, then History, Search and Help. Every picture is drawn by the panel's own code from live data, so the tour always matches the panel; click a progress dot to jump to a card.

## 0.79.2

- **Manual in sync with the panel**: Sheet Rig, Photo References, Suzanne, the More drawer and Library › Parts are gone from the manual; the two tab rows, Snap button, fixed favorite slots, Favorite sets, the new Library, Create › Parts sizes, Blend Union, Bridge in the History, Face to Face in Object Mode and more are documented. Every page is rebuilt from the add-on with one command, and a check fails when the manual and the panel disagree.
- Take the Tour and Bridge tooltips updated.

## 0.79.1

- **Tabs**: every tab shows its category colour (the open one at full strength); the second row sits on the first row's columns, and all tab names use one size and baseline.
- **Folded panel**: the tab shows exactly the header's MAKO fin.

## 0.79.0

- **Library redesigned**: the tab uses the same tile grid and height as every other tab (it used to grow to ~660 px). Row 1: Simple · Plastic · Metal · Glass · Wear & Dirt · Place; a family opens a drawer of small swatches with a larger preview on hover; Edge wear / Dirt sliders in the drawer. Row 2: Save as Kit, your kits with thumbnails, +N; right-click a kit: Rename, Delete, Folder.
- **Parts live in Create only** (Library › Parts duplicated it): Bolt, Nut, Rivet, Vent, Slot, Spring; right-click Bolt / Nut / Rivet for size M3–M16, head (Hex / Round) and shaft. Old favorites to the Library parts keep working.
- Favorite sets: every mini icon shows the tool's own glyph; the built-in Retopo set uses Auto Symmetry and Topo Guide.

## 0.78.0

- **Snap button** in the Pivot card (row 2, between View and Flatten): the magnet half toggles snapping (Shift+Tab), the other half shows the target and opens a chooser (click = only that one, Shift+click = add; Base, Align Rotation, Backface Culling, More › Blender's popover). Alt+click cycles Vertex › Edge › Face › Increment. It reads and writes Blender's own snap settings; amber while a Live surface is on.
- **Favorites keep their keys**: 8 fixed slots. A favorite whose tool is gone stays in its slot as a ghost (right-click to clear) instead of shifting every key after it. Ctrl+1–8 puts a tool exactly in that slot.
- **Favorite sets**: hover the favorites row for the set name; click for your sets with their icons, Update, Save as new, Import / Export (.json), Undo load. Right-click a set: rename, delete, Edit Mode (loads by itself in Edit Mode). Profiles now point to a set. Sets survive updates.
- **Edge Cutter** leaves a closed part (Round, Chamfer, Continuous) on cubes, cylinders, bevelled blockouts and booleaned parts.
- **Bridge** records a History step (Cuts, Twist, Smooth) you can change later; Quick Bridge merged into it.
- **Face to Face** works in Object Mode: click a face on the part to move, then a face on the target.
- **Mirror by ID** pairs loose symmetric islands (eyes, teeth).
- **Smart Retopo / Auto Quads**: tiny edges are welded first, no more false "needs to be manifold" warning.

## 0.77.1

- **Updating with Blender open**: a Mako modal tool that is running when the update installs is closed cleanly (its overlay, crosshair cursor and header no longer stay on screen); leftover timers are removed; turning the add-on off and on keeps the panel clickable; the settings backup is saved before unregister.
- A favorite pointing to a tool that left the panel shows a short note instead of a console error, and stays saved.
- Updater: a refused zip reports an error instead of "Installed"; the "updated" card shows the version actually running, once, also after an update through Blender's Extensions or drag and drop; "Installed · up to date".

## 0.77.0

- **History rebuilds the same every time**: Round Hole / Circle, Extrude edge order and Boolean Cleanup no longer depend on memory order.
- **Edge steps find all their edges again**: a Bevel on 35 edges no longer comes back on 13 after an earlier change.
- **Support Loops**: no collapsed loops next to straight non-hard edges, one tiny corner no longer shrinks every loop, no stray points or zero-area faces.
- **Edit Mode**: changing a step keeps your selection.
- **Card**: a step whose tool broke shows *failed* (with the reason) instead of *not found*; off and skipped ghosts say so; Unlock keeps the picked step; Clear Sharp hover keeps Sharpen's modifiers; clearer lock toasts.
- Manual: History page updated (right-click menu, five-second Delete History, failed tag).

## 0.76.0

- **Two rows of tabs, no More**: Create · Curves · Cuts · Finish · Retopo · Measure, then Origin · Edit · Deform · Display · Library. Every section is one click away.
- **MAKO Mesh** in the header: the first tool of the Mako Suite.
- **Measure, simpler**: Photo References left the panel. Measure is real size, ruler and scale check.

## 0.75.0

- **Less to learn**: Suzanne and the Model Sheet (Sheet Rig) left the panel, the palette, the tour and the shortcut sheet; the Sheet's ' keys no longer take keys from Blender. (Files that already have a sheet still open.) The tour's fourth card is now Cuts & finish.
- **Cable** can be drawn in empty space — on the ground or at the 3D cursor's depth when there's no part under the mouse — instead of a Python error.

## 0.74.3

- Measure tab names say what they act on: Add Sheet, Edit Sheet, Sheet Scale, Show Sheet, Real Scale, Build On, Bake Scale, Exact Size, Scale Check (they were shortened to "Add", "Edit", "Scale", "Show"…).

## 0.74.2

- Mirror X / Y / Z now keeps the side where your part is and copies it to the other side. Before, with Bisect on, a part modeled on the negative side was cut away and the empty side was mirrored. Tested with parts moved off the world origin, History steps (extrude, subdivide) and every Center option (Part, World, Cursor).

## 0.74.1

- The favorites row always shows each slot's key number (1–8), not only while the pointer is over it, so you can see which key runs which tool.

## 0.74.0

- **Blend Union** (Cuts › Clean up): join parts that go into each other with a round fillet where they meet — a rolling ball sweeps the seam and builds a clean quad fillet strip; everything outside the fillet stays exactly as it was. Radius, Resolution and Smoothness stay editable in the History; a "Soft (SDF)" option blends everything instead. Spots too tight for the ball stay sharp and are reported; the result is always closed.
- **Boolean fixes**: a self-overlapping cutter (mirrored about its origin, tight Array Cuts, joined cutters) no longer erases the part; tight Array Cuts no longer leave open edges; a cutter tangent to a face or touching an edge stays manifold (Manifold solver when it helps, Boolean Cleanup splits touching edges, welds don't join parts that only touch); Apply Cuts refuses an empty result, keeps zero-area faces from opening holes, refuses shape-key parts up front, and is ~10× faster with many cuts; Quad Cage of a negatively scaled part is no longer inside out.

## 0.73.0

- **Drawer focus mode**: opening Origin, Align, Mirror, View… dims the whole panel except the button you clicked (lit in blue); the drawer flies out beside the panel, level with that button, with a small notch — to the left of a panel on the right, to the right of one on the left (under the Pivot card in narrow views). Buttons get a soft blue tint on hover.
- **Smooth fold / unfold**: the panel slides as one cached image at 60 fps; no tooltip or balloon flicker while it moves. Folded tabs hug the view's edge.
- **Elegant dock preview**: dragging a floating panel to an edge shows a translucent blue ghost of where it will dock, with a "Dock left / right" label, instead of the white marking.
- **Soft shadow** and a little volume on the panel, drawers, cards, palette, shortcut sheet and tour.
- **Navigation**: the panel works in a second window; it keeps clear of the toolbar, sidebar and navigation gizmo; a header at the bottom is respected; Ctrl+Space / Ctrl+Alt+Space keep the panel's place; stray clicks no longer leak to the view (e.g. after the fold arrow); trackpad and 3D-mouse navigation pass through while Mako tools run; right-click-select users keep their selection (the ring keys are skipped).

## 0.72.5

- Fix: on some systems the panel's bold text was blank (the MAKO wordmark, Mirror X/Y/Z, Apply L/R/S, History and card titles). The bundled bold face is turned off; bold text uses Blender's own UI font again, which always draws.

## 0.72.4

- New **Midnight** theme: a near-black interface with a soft radial glow in the middle of the 3D view (Display › Blender theme).
- The panel's bold face now ships as TrueType instead of WOFF2 and is checked after loading; if it can't draw, Mako falls back to the regular face. Fixes the wordmark and the Mirror X/Y/Z and Apply L/R/S letters showing blank on some systems.

## 0.72.3

- Origin To Top / Base (and the 3D cursor's Top / Base) now follow the world's top and bottom, also on parts turned upside down (they used to swap on parts created with a rotated 3D cursor).

## 0.72.2

- New parts are created upright at the 3D cursor (like Blender's Add with Align: World). A rotated 3D cursor no longer flips them — Suzanne used to come in upside down.

## 0.72.1

- Folding a floating panel with its arrow now sends the small tab to the nearest side of the view, instead of leaving it floating where the panel was.

## 0.72.0

Release candidate for 1.0. **Requires Blender 4.5 LTS or newer** (tested on 4.5, 5.0, 5.1, 5.2 and 5.3). Blender 4.2–4.4 users can keep 0.71.

- **A panel you can read at a glance**: tabs in job order (Create › Curves › Cuts › Finish › Retopo › Measure), labelled families, one tab per tool, a distinct icon for every tool, "what + when" tooltips, Extras hidden by default, palette search by purpose ("hole", "round edge", "clean boolean"). Header wordmark is now "MAKO".
- **Quad Draw smart Shift fill**: Shift previews exactly the quad that will be made under the cursor — reusing border edges and dots, continuing strips, filling gaps and holes, a triangle only when no quad fits, never overlapping; Shift+Wheel tries the next candidate; works with symmetry. Many Quad Draw fixes and much faster hover.
- **Hard-surface**: Smart Menu (Shift+Q), Repeat Cut (Alt+Shift+R), Bevel Width (drag on many parts), Strip Width (resize chamfers/fillets keeping UVs), Draw Cutter Make/Intersect modes, point snapping, fine depth and % of wall; Boolean Cleanup keeps cuts live; To Fillet/Unchamfer handle closed loops and corners; Sharpen covers later cuts; consistent modal keys and clean Esc/right-click exits.
- **History**: right-click step menu (Rename, Duplicate, Turn Off, Bake up to Here, Unlock, Copy to Selected, Delete), deterministic rebuilds, 5–6× faster drags, safe Delete History confirm, safe on linked/override data.
- **Retopo**: Quad Cage after Sharpen grades A, Auto Quads on open meshes and redo in place, tighter UV packing on hard-surface parts, unsaved-file bake warning, design found by pointer (not by name).
- **Smart Inset** is 10–30× faster on dense meshes.
- **Contact Us / Send Feedback** dialog (email or GitHub issue; you see everything before it's sent).
- **Fixes**: Sculpt Remesh crash on tiny/flat parts, Origin on linked duplicates, STL mm export scale, Section View naming, Show Dimensions speed, scene-update cost with many objects, Shift+Right-click 3D cursor kept (Tools ring on Alt+Right-click), Weld/Emboss/Terrain/Scatter on older Blender, timers left after disable, the updater verifies the download's SHA-256, bug reports no longer include file paths.
- English UI review (US spelling, consistent key notation, standard industry terms). Licences (GPL, OFL, BSD) now ship inside the package.

## 0.71.0

- **Quad Cage**: field-aligned layout (cross field from curvature, borders and strokes); about half the poles overall and two thirds fewer on curved areas, 0 on hard edges. Four-sided patches become clean grids. New Topology option: Auto / Keep / Remesh — light, mostly-quad meshes are cleaned and given holding loops instead of remeshed (default cube: 5,578 → 54 faces).
- **Auto Quads**: guide strokes steer the flow; non-closed meshes are repaired automatically or the exact reason is shown, and the selection is always restored.
- **Smart Inset**: Alt + mouse is navigation again (outset moved to O); typed values; Ctrl+Z cancels; vertices inside the region follow the rim.
- **Edit Mode**: Create tiles add the primitive into the edited mesh; curves, Make Live and cutters explain instead of silently leaving Edit Mode.
- **Keys**: one smooth-preview implementation owns Alt+1/2/3 and PageUp/Down; with Maya keys E is Rotate and the extrude step is Ctrl+E.
- **Quad Draw**: hover on a 2M-triangle mesh drops from ~220 ms to a few ms.
- **Export**: Studio QC runs first (Auto / On / Off), with a report, Select buttons and Export Anyway.
- Fixed a crash in Smart Retopo / Auto Quads when the voxel step could not be applied.

## 0.70.0

- **Every overlay closes like it should**: drawers, cards and menus close on a click anywhere outside them, in any view, or Esc; only one is open at a time; keys don't fire behind them.
- **Keys 1–8** follow one rule over the panel and the view; Edit Mode 1/2/3 stay vertex / edge / face.
- **N key** is Blender's sidebar again by default; the panel has Ctrl+Alt+Shift+Space, and "N key shows / hides the Mako panel" in Preferences.
- **Small views and 2x**: the panel folds its chrome so the tools always keep a row; the palette, shortcut sheet and tour fit.
- **Settings kept**: tone, darkness, place, Pivot bar and retopo density survive File › New and a restart.
- **Sheet editor**: Ctrl+Z / Ctrl+Shift+Z inside, right click cancels only the drag, Esc asks when there are changes, Auto keeps your boxes, other editors keep working.
- Real bold font, a refused tool says why, History drag is one undo step, curve History card restyled, What's new with real notes, new icons for the hard-surface tools.
- Panel draws about 35% faster.

## 0.69.0

- **Draw Cutter**: draw a box, circle, polygon or lasso cutter right on the surface under the mouse; snap to its grid, pull the depth (T = through all), modes Cut / Slice / Union / Inset, bevel, mirror and array on the cutter, typed sizes, live result. The cutter stays live and Adjust Draw Cutter changes it later.
- **Sharpen / Step / Clear Sharp**: one click marks sharp edges and bevel weights and sets up Bevel, Weld, Auto Smooth and Weighted Normal, with Soft / Medium / Hard presets. An editable History step.
- **To Fillet / To Chamfer / Unchamfer**: turn a chamfer strip into a round fillet, a fillet back into a chamfer, or remove it back to a sharp corner, keeping the surrounding topology.
- **Boolean Cleanup**: welds seams, removes slivers and zero-area faces, dissolves coplanar splits and fixes normals, with a report.

## 0.68.0

- **Panel polish.** Text contrast of at least 4.5:1 and stronger borders on Black, Graphite and Abyss; one state language (blue = selected, category colour on icons, amber/red only for warnings); 10 px minimum text.
- Tiles are flat at rest and fill with their category colour on hover; the tip line shows the tool's name, what it does and its shortcut; short views scroll by whole rows.
- Measure has a Real scale strip and a separate Sheet group; section-cut tools moved to Cuts. Retopo tips wrap, and greyed tools say why.
- History card: drag a step to reorder, compact buttons, and a red Delete History that asks for a second click.
- Header: Search opens the command palette; clicking the wordmark opens About (What's new, Shortcut sheet, Tour, Profiles, Check for updates, Report a bug). Every card closes on a click outside or Esc.
- Hovering a History step shows a ghost of the part at that step.
- New icons for NGon, Helix, Apply Blend, Edit Edge Flow and Mirror; sharper small icons.
- Sheet editor and HUD restyled; Quad Draw menus and HUD use the panel style.
- An older or unknown version is never offered as an update.

## 0.67.0

- **Smart Inset: Spread mode (new default).** On dense rounded corners every outer vertex keeps its own inner vertex: no merges, no crossings, and the inner corner stays round in proportion to the outer one. Where nothing is squeezed the result is exactly Blender's inset. C in the modal cycles Spread / Collapse / Clamp.
- **Auto Quads**: one-click quad retopology (face target, hard-edge angle, symmetry, guide strokes, adaptive density), 100k–2M triangle sources in seconds.
- **Patch Patterns**: fill a border with grid or 1/2/3-pole layouts; mouse wheel cycles them (Shift+wheel inside Quad Draw).
- **Bake from Live**: normal/AO maps from the high mesh onto the retopo, with UVs made if missing and a preview material.
- **Auto Seams + UV**: seams from patches, sharp edges and angle; even texel density, packed 0–1 or UDIM; checker preview.
- **Autosave**: recovery copies every 3 minutes, without touching the open file; Ctrl+S is safe inside tools.

## 0.66.0

- **Quad Cage**: turns a boolean result into an all-quad, manifold cage ready for subdivision. Hard edges are found by angle or by sharp / bevel weight / crease marks; holes get evenly spaced loops; support loops (or creases) keep edges hard after SubD. The design is kept hidden, and Cage → Design goes back.
- **Clean to Quads**: a light in-place cleanup, with an optional all-quads split.
- **Topology Guide**: grades the mesh A–F and marks problems in the viewport with short tips (poles on curves or hard edges, tris and n-gons on curves, unheld hard edges, thin faces, uneven spacing, dents and pinches on the SubD result). The report has Select buttons.

## 0.65.1

- **Command palette** (Alt+Space): fuzzy search for every tool, recent tools first, Ctrl+1–8 sets a favorite.
- **Shortcut sheet** (hold ? or F1, tap to pin): the keys for your current settings and mode.
- **Tour and What's new**: four short cards on first run; after an update, a card lists what changed.
- **Profiles**: Hard-surface, Retopo and Sheet layouts; save your own, switch, import/export JSON to share with a team.
- **History preview** (API): a ghost of the part at any step, built on a throw-away mesh.
- New docs: manual (15 pages), video scripts and a demo scene script in `docs/`.

## 0.65.0: Maya parity for modeling

- Make Live for all tools: with a Live surface, moves, rotates, scales, extrudes, slides, smoothing and soft-selection keep the vertices on it (your snap settings come back when Live is off). Option: Live for All Tools, Live Offset; button Stick Selection to Live.
- Soft Select like Maya: Surface / Volume / Global falloff, 7 curve presets, X symmetry, falloff colors on the vertices. In Edit Mode, B taps it on/off and B+drag sets the radius — when Maya keys are on (or the "B Key (Maya)" option); otherwise B stays Blender's box select.
- Studio QC: UV overlaps and flips, n-gons in deforming areas, loops around holes, naming rules, frozen transforms, baked history, triangle budget; profiles Game prop / Film hero subD / Creature rig-ready, save/load as JSON, optional check on save.
- Multi-Cut: Shift snaps to 10% steps with a readout, Ctrl previews a loop, middle-drag slides the new cut.
- Bridge (segments, twist, smoothness) and Append to Polygon (click a border edge, then points, Enter).
- SubD Preview: Alt+1 cage, Alt+2 cage + smooth, Alt+3 smooth, Page Up/Down level; creased edges shown.
- Topology guard: Lock Topology warns when vertex count or order changes; Transfer by ID copies positions from a mesh with the same order.
- Decals: click a face to place a decal that hugs it; wheel scales, Ctrl+wheel spins; Panel Line, Vent Grille, Warning Stripe presets (no image files) or your own image.

## 0.64.4: Fixes from the QA review

- Sheet Rig: opening the split editor on a sheet made of several images (or converted from old Front/Side photos) and pressing Enter no longer deletes the views of the other images.
- Bake Sheet Scale no longer scales a linked duplicate that isn't built on the sheet, nor shrinks non-mesh objects.
- Favorite keys: digits typed into a 3D text stay digits; 1/2/3 stay smooth preview when Maya keys use them (and Alt+1/2/3 when favorites are on Alt); holding a key runs the favorite once.

## 0.64.3: Drawers close when you click away

- A Pivot drawer (Origin, Cursor, Mirror…) closes with a click anywhere outside it — elsewhere in the panel or in the viewport — or with Esc; no need to press its close button.

## 0.64.2: History no longer says "no steps" when it has them

- The History bar showed "no steps yet" when a part had steps but none was picked (after undo, copying or a rebuild); it now shows the steps.
- The panel redraws as soon as a step is added, deleted or picked (its cached image could stay stale).

## 0.64.1: Favorite keys everywhere; a darker panel on demand

- Keys 1–8 run your favorites anywhere over a 3D view, not only with the mouse over the panel. In Edit Mode, 1/2/3 stay vertex/edge/face (4–8 run favorites); an option lets favorites take 1/2/3 too. Empty slots keep Blender's meaning. Preferences › Favorite keys: 1–8 in the 3D view / Alt+1–8 / only over the panel.
- Darker panel: a new Abyss tone and a Darkness slider (Display), or Ctrl+wheel over the panel. Text and category colors stay as they are.

## 0.64.0: Model Sheet Rig, Smart Inset, multi-viewport fixes

Mako Sheet Rig (new)
- Measure › Add Sheet (or Retopo › Model Sheet): drop one model sheet; the views (Front, Side, Back, Top) are found and split, then placed on their axis planes at the 3D cursor.
- Split editor (Ctrl+'): drag corners, pick each view (Tab), flip (F), line up the Top/Bottom bars and the Center line; the misalignment shows in %.
- Each view shows only in its matching ortho view, is never selectable, and survives Local View. Depth modes: Behind / Depth / Over (Shift+'). ' hides it in the viewport under the mouse. A small HUD per viewport: opacity, depth, scale, Edit.
- Real scale from two points; Sheet + Model scaling keeps meshes "built on sheet" in proportion; Sheet-only scaling around a landmark; Bake Sheet Scale.
- Quad Draw's plane depth, depth lock and World symmetry use the sheet's origin. Old photo references convert to a sheet.

Smart Inset (new, now the default inset)
- Never folds over itself: short edges merge, crowded vertices stop before crossing. Collapse or Clamp mode, even thickness, depth, outset. Used by I, the ring menu and the panel; the old inset stays available.

Multi-viewport and UI
- Edge bars no longer show in several viewports (or a second Blender window); floating windows belong to one window and can't get lost under headers or other editors.
- The "up to date" message is no longer cut off.
- Thin and tiny viewports: the panel gives way (small tab) instead of overlapping.
- History card: To Sel. copies a step to the selected parts; locked steps show a lock and a divider; Bake is now "Delete History".

Modeling fixes
- Clean + Bevel repairs or warns on broken boolean results; overlapping cutters get different depths.
- Instant Cut handles self-crossing strokes and has a redo panel; Place on Surface too (no copied arrays, rows work).
- Tubes on arcs/helices are watertight and don't self-intersect; emboss letters fit the face.
- Check Mesh reads the final result and counts doubled verts, self-intersections and poles.
- Booleans warn on open parts; exports of unsaved files go to Documents/Mako Mesh Exports.
- Smart Retopo symmetry has a clean seam; contour rings don't twist; Dynamic Duplicate spacing follows the part's size; Auto Support after a bevel no longer makes zero-length edges.

## 0.63.2: A History you can trust

- Hand edits are no longer lost on rebuild: a centered scale/rotate, and seams, sharp edges, creases, bevel weights and smooth shading set by hand (recorded as a "Manual edit (marks)" step).
- Rebuilds are repeatable: the same History always gives the same mesh.
- Shift+D copies and separated parts no longer share History data; linked duplicates (Alt+D) share one History, like Maya instances.
- Variable Bevel / Clean + Bevel steps: Off hides their modifier, Delete removes it; duplicated steps get their own.
- Steps can't be moved across a lock (checkpoint); no more empty "Manual edit" steps.
- New: copy the active step to the other selected parts.
- Dragging a value on the last step of a long History is about 10–30× faster.

## 0.63.1: Fixes from the modeling stress test

- Check Mesh no longer freezes Blender on non-symmetric or non-manifold parts.
- Smart Retopo works on meshes over 4000 vertices again (and leaves nothing half-made on failure).
- USD Cage export can run (its button was always disabled).
- Extrude in vertex select mode no longer extrudes loose vertices into spikes when faces are selected.
- Changing a cylinder's Radius no longer turns it into a cone: Top Radius follows unless you tapered it.

## 0.63.0: The redesigned panel and 14 new tools

Panel
- Icons are rasterized with 4×4 supersampling and snapped to whole pixels: smooth edges, no jaggies, no blur.
- One type scale (9/10/11/13), a 4 px spacing grid, whole-pixel boxes at every UI scale; fits at UI scale 1.5 and in small views.
- One brand accent, Mako Electric blue, for the logo, selection, toasts, History and updates; category colors keep their saturation. New fin logo with the MAKO wordmark.
- Pivot in groups: Origin, Cursor, Mirror X/Y/Z and Apply L/R/S as segmented controls with readable letters (axis colors), one View control for Wire/Solid/X-Ray, Flatten (with Local inside), Gizmo, Align. A corner wedge marks buttons with options; the caption says what each does and its shortcut.
- Drawers open over the panel with text choices and never push the layout; History never moves.
- Retopo tab shows the 3 steps (Select → Make Live, optional → Quad Draw); Measure units are one m/cm/mm control; clearer tool names.
- Tiles are flat until hovered; favorites 28×28; toasts rise and fade 8 px under the panel.
- Preferences: Extra modules (Sculpt, Simulation, Rig, Nature — off by default), Decorative animations (off), Reduce motion.

New tools
- Variable Bevel, Vertex Bevel, Clean + Bevel (smart bevel after booleans), Dynamic Duplicate, Place on Surface, Auto Symmetry, Look presets (Clay / Glossy / Curvature), Check Mesh (rig-ready report with Select buttons) and Mirror keeping vertex IDs, USD and Alembic cage export with creases, Target Weld, Edit Edge Flow, vertex creases, relative Support Loops, Maya Keys, Instant Cut.

## 0.62.0: Quad Draw at Maya parity

- Ctrl+click inserts a loop where the cursor is along the edge (preview follows); Ctrl+middle-click inserts it centered.
- Relax modes (M): Auto-Lock, Interior, Border, All. Shift+middle-drag relaxes only the selection. R needs a second press to relax everything.
- Symmetry on X, Y or Z (Shift+X), in Object or World space (Ctrl+X); points near the plane snap onto it and the mirrored half keeps its vertex order.
- Plane mode: D locks the depth at the 3D cursor, Ctrl+D at the hovered vertex; unlocked, near and far points are no longer averaged (no more nose-from-cheek depth).
- Right click opens a Quad Draw options menu (auto-weld, weld tolerance, relax mode, symmetry, surface offset, snap to back faces, plane/surface, depth lock). Enter ends the tool; Y re-enters it (with Maya navigation on).
- Weld tolerance in pixels, shown as a ring while dragging; auto-weld can be turned off. Surface offset adjustable; snap to back faces toggle.
- Make Live adds a light tint instead of forcing a wireframe on heavy sculpts (wireframe only up to 150k faces, or on demand).
- With Maya navigation off, Alt+click no longer deletes faces (Ctrl+Shift does; Alt-delete is an option).
- Contours on open meshes keep their ends; ring count changes after undo no longer duplicate a ring.

## 0.61.10: Clearer icons

- 26 icons redrawn so none look alike at panel size: Vent, Spring, Mirror X/Y/Z (one shared glyph), Apply Location/Rotation/Scale, Flatten vs Push, Smooth vs Wave, Inset, Hole, Retopo, Deform, Lattice, Grid, Make Live, Local, Torus, Ellipse, Wire, Solid, Sphere.

## 0.61.9: Fixes from the QA pass

- Contours (C) now make rings when you drag; Esc goes back to Quad Draw instead of closing it.
- Patch previews survive Ctrl+Z, can be filled again after being taken out, keep the dots when cancelled, and no longer error on the wheel.
- Right click on the panel during Quad Draw opens the button's options instead of ending the tool.
- Turning the add-on off and on again no longer leaves the panel deaf to clicks.
- History and drawers stay inside the panel in short views; closed viewports' settings are forgotten; More never opens an empty grid; favorites added from search show at once.

## 0.61.8: Blender opens with the panel as it comes

- Opening Blender no longer brings back sections left floating or on the edges last time (Retopo used to open in its window): the panel starts on Create, nothing pulled out.
- Want them back every time? Preferences › Mako › Keep floating windows between sessions.

## 0.61.7: UI polish pass

- While updating, the header shows a short "Updating 42%" / "Installing…" / "Updated ✓" that never runs under the buttons.
- Tooltips no longer cover what they explain when the panel is docked left or the view is narrow.
- History: the object name no longer overlaps the step count; "Record" is readable; its rows, the Origin/Cursor options, floating windows and edge bars use the new icons and colors.
- Tool names break at word boundaries (or after "/") before being cut; grey hint text has stronger contrast.
- Pointing at a top button also names it in the header; favorite numbers sit inside their slots; Save/Load are proper buttons; m / cm / mm tiles show their own unit; the tucked tab is rounded and its arrow points the right way.

## 0.61.6: Darker, richer, the shark is back

- The A2 panel is a shade darker and the category colors are more saturated.
- The Mako shark is back as the logo in the panel's header.
- Messages such as "Mako 0.62 is available" show just under the panel instead of covering the History bar.

## 0.61.5: The top buttons say what they do

- A thin line under the Pivot buttons shows the name and job of the button under the mouse ("Mirror Y · mirror across Y", "Gizmo · gizmo axes"…), without making the panel bigger.

## 0.61.4: Names with room to breathe

- Tool names under the icons keep a margin on both sides and wrap onto two lines instead of running into each other ("Make Live", "Quad Draw", "Relax on Surface"…).
- The category tabs share one text size that fits the longest name, with room around each.

## 0.61.3: New icons everywhere

- 233 new line icons in the A2 style: every tool of every section, the More chips (Origin, Edit, Finish, Sculpt, Sim, Rig, Nature, Display, Library) and the remaining buttons. The old colored icons no longer show in the A2 panel.

## 0.61.2: More is a real tab

- The More tab works like the other tabs: it shows the extra sections as chips with the tools of the one picked. Clicking a category tab closes it, so the chips no longer sit under Create.
- More remembers the last extra section; closing it goes back to the last category.

## 0.61.1: Black panel

- The A2 panel is near-black by default, like the classic one. The charcoal look is still there: Display › Panel tone › Graphite.

## 0.61.0: The new Mako panel (A2 · Graphite)

- A compact graphite panel, 264 px wide, whose height hugs its content instead of running to the bottom of the view.
- New line icons for every tool, one color per category: Create amber, Curves cyan, Deform violet, Cuts coral, Measure lime, Retopo pink.
- Two pivot rows (Origin, Cursor, Mirror X/Y/Z, Apply L/R/S; Wire, Solid, X-Ray, Flatten, Local, Gizmo, Align, History). One-action buttons click straight through; right-click opens their options. Origin, Cursor, Flatten, Local, Gizmo and Align open their options on click.
- Favorites 1–8 above six category tabs; the other sections sit behind a "More" tab. Up to 12 tools show at once, the rest behind "+N".
- History is one line at the bottom and opens into the full card.
- The classic panel is still there: Display › Panel style › Classic.

## 0.60.3: Every viewport on its own; a lighter panel

- Folding a section card, moving or docking the panel, and toasts now stay in the viewport where you did it. Reset Panel Layout puts every viewport back to the default.
- The panel no longer redraws every viewport several times a second while the mouse rests on a button; tooltips redraw only their own viewport.
- Moving vertices or objects no longer rebuilds the panel every frame in every viewport; it refreshes once you stop.
- Panel images of closed viewports are freed, and a drawing error no longer turns the panel cache off until restart.

## 0.60.2: Contours for limbs; model sheet depth

- C turns on Contours: drag a line across an arm, leg or any tube-like part of the Live surface and a ring of evenly spaced points wraps around it. The next stroke makes another ring and bridges the two into a tube. The wheel changes the points on the last ring. C or Esc goes back to Quad Draw.
- Drawing on the plane over model sheets: dragging a point in a side view keeps the depth it got in the front view (and the other way round), so you can block in front and set depth from the side.

## 0.60.1: Quad Draw patches

- F by a hole (a closed border with an even number of edges) fills it with a quad grid laid on the surface. Wheel turns the grid, Ctrl+wheel changes its shape, click/F/Enter keeps it, Esc or right click takes it out.
- Drop an even ring of dots and press F inside it: the dots are joined into a border and filled the same way.

## 0.60.0: Quad Draw diagnostics and Maya loop keys

- Live diagnostics while drawing: face, triangle, n-gon and pole counts in the corner; poles, triangles and n-gons are marked on the mesh.
- On a Live surface, vertices and edges on the far side of the mesh can't be hovered or picked by mistake.
- Pen pressure drives the Shift relax brush.
- Ctrl+Shift+click on an edge deletes its whole edge loop (a border loop takes its faces); on a face it still deletes the face. The loop lights up red first.
- Ctrl+Shift+middle-drag slides an edge loop along its quads.
- Tab+middle-drag extends the whole border at once.

## 0.59.9: Each viewport keeps to itself

- Opening a section, minimising the panel and edge-docked sections now only affect the viewport you did it in.
- Docking right no longer hides the navigation gizmo or closes the sidebar in viewports where the panel is off.
- Quad Draw leaves clicks over the Outliner, Properties, toolbar and sidebar alone, and ends cleanly if its object is undone away or deleted.
- Slow tooltips appear again when several viewports show the panel.
- Closed or joined viewports no longer leave an invisible panel that eats clicks.
- Clicking the toolbar or sidebar no longer closes the History balloon.

## 0.59.8: Quad Draw is faster and safer

- Hover and clicks find vertices and edges from a cached screen projection: on a 50k-vertex mesh, hover went from about a quarter second per frame to a few milliseconds.
- Letting go of a vertex or edge no longer welds it onto its own neighbour (short edges used to collapse).
- With Maya navigation on, Alt + mouse orbits, pans and zooms inside Quad Draw instead of deleting a face or ending the tool; Ctrl+Shift+click deletes.

## 0.59.7: Quad Draw moves edges

- Hovering an edge in Quad Draw lights it up; click and drag moves the whole edge (both vertices together).
- On a Live surface the edge stays on it; on the plane it moves facing the view. Ends weld to nearby vertices on release.

## 0.59.6: The tuck arrow works per viewport

- Tucking the Mako panel away with the arrow (or bringing it back) only affects the viewport you clicked in; other viewports keep their own state.
- Reset Panel Layout brings the panel back in every viewport.

## 0.59.5: Quad Draw leaves Mako's windows alone
- **With Quad Draw on, the mouse over Mako's panel, a floating window, an edge bar or a balloon works as usual:** you can drag the window or press its buttons. Before, Quad Draw took the click and dropped a point there.

## 0.59.4: Floating windows go across split viewports
- **A floating section window is no longer stuck in the viewport it was opened in.** With the 3D view split, drag it over the border into the other viewport, or park it in any corner of the window; while it straddles the split, each viewport shows its part.
- **Places saved by older versions** are moved once, so each window stays where it was on screen.
- Floating windows now go over the 3D views only; they can't cover other editors (Outliner, Properties, Timeline).
- They no longer keep clear of the docked panel: you choose where they sit.

## 0.59.3: Quad Draw: moving a vertex works again; works in every viewport
- **Fixed a Python error when dragging a vertex in Quad Draw.**
- **Quad Draw follows the 3D view under the mouse:** with the view split (perspective, side, front…), hovering and grabbing vertices, dots, quads and loops work in whichever viewport you're in, orthographic views included, not only the one it started in.

## 0.59.2: Quad Draw: corner quads stay in place, Alt deletes, vertices light up
- **Completing a quad from a corner** (Shift) no longer throws the new point far away. On the drawing plane, new points now sit at the depth of the points already drawn near the mouse; the 3D cursor is only used for the first ones.
- **Alt over a face** turns it red; Alt + click deletes it. Ctrl + Shift still works too.
- **Hovering a vertex** lights it up: press and drag to move it (let go on another vertex to weld).

## 0.59.1: No flicker while resizing a viewport
- **Resizing a 3D view no longer makes the Mako panel flicker:**
  - While the size changes, the panel is drawn straight to the screen instead of rebuilding its cached image every frame.
  - The cache is rebuilt once the size settles, and only used from the next frame.

## 0.59.0: Quad Draw without a sculpt: draw on a plane
- **Quad Draw no longer needs a Live part.** Without one, it draws on a plane that faces the view and goes through the 3D cursor. That's poly-by-poly modelling over a model sheet: lay out the loops and the edge flow first, with no sculpt underneath.
- **P switches** between the plane and the Live surface while drawing.
- **A model sheet** (a few faces with a picture) is never drawn into: Quad Draw starts a new "Poly Draw" mesh. If another mesh is active, it adds to that one.
- All the Quad Draw moves work on the plane too: dots, quads, corners, loops, strips, relax and symmetry.

## 0.58.1: N hides the panel in one viewport only
- **With the 3D view split into several viewports, N over one of them hides the Mako panel there only** (with its floating windows and edge bars). The others keep theirs, so reference viewports (model sheets) stay clean. N again brings it back there.
- Opening the sidebar's Mako tab no longer opens or closes the panel in every viewport.
- Blender's own sidebar is still under View › Sidebar.

## 0.58.0: A Retopo section; Quad Draw works more like Maya's
- **New Retopo section** (after Sculpt), in three steps:
  1. Make Live the surface to draw on.
  2. Draw quads by hand: Quad Draw, Relax on Surface, Stick to Surface.
  3. Or let Mako do it: Smart Retopo.
  It left the Sculpt section.
- **Quad Draw:**
  - **Shift by an open corner of a quad** previews and completes the square, with a new point where the mouse is. Over a free dot, Shift still fills from the nearest points.
  - **Ctrl by an inner edge** previews the edge loop and a click cuts it, like Maya. By the border, Ctrl still extends.
  - **Tab + drag** lays a strip of quads, like Maya's Tab extend.
  - **Dragging a vertex** lights up the vertex it will weld to before you let go; the weld reach is a little wider.

## 0.57.0: GIZMO row: rebuild a local gizmo from the selected points
- **In Edit Mode, GIZMO › Fit builds the gizmo's axes from the selected points:**
  - X along the group, Z square to their plane (facing like the surface), Y the third.
  - The pivot goes to their middle and the Scale tool comes on.
  - Then scale on an axis as usual (drag the handle, or S then the axis twice). Scaling to 0 lays them flat, even on a part that lost its local axis.
- **Normal, Local and Global** switch the gizmo back to Blender's own axes.

## 0.56.1: FLATTEN row in Edit Mode, like scaling to 0 on an axis
- **In Edit Mode the panel's bottom rows become FLATTEN and LOCAL.** They press the selected points onto one plane: each point keeps its place on the plane and isn't merged, like scaling to 0 on one axis in Maya.
  - **Auto:** onto the plane they lie closest to, no axis needed.
  - **View:** flat in depth as you see them, like scaling to 0 on the depth axis.
  - **X / Y / Z:** world axes.
  - **LOCAL X / Y / Z:** the part's own axes.
  - **Min / Mid / Max:** at which level they end up.
- Each one is a History step; its balloon lets you switch the plane later.

## 0.56.0: Put points on one plane, no local axis needed
- **In Edit Mode, ALIGN X / Y / Z gives the selected points the same X, Y or Z** (world), all on one level, even on a rotated part whose local axis is lost. Min / Mid / Max picks the level: the lowest point, the middle or the highest.
- **Flatten is smarter:**
  - Auto finds the plane the points lie closest to.
  - On a row of points across a part (an edge loop), it presses out their ups and downs along the surface and leaves each where it is along the row.
- **Its balloon offers:**
  - Plane: Auto, Normal, X, Y or Z.
  - Level: Mid, Min or Max.
  - Influence.
- Every flatten is a History step, changeable later.

## 0.55.0: Curves have a History
- **A curve's History lists, in order:**
  - its shape (Base: Rectangle, Circle…);
  - what makes it solid: **Tube** (round tube along the curve) and **Ribbon** (a wall raised from the curve);
  - its modifiers.
- **Pick a row** and its values are in the balloon: tube radius, divisions around and along, cap ends; ribbon height and offset; or the shape's size and corners.
- **The eye turns a Tube or Ribbon off** and remembers its size, so it comes back the same. **× removes it.**
- **+ Tube and + Ribbon** add what isn't there yet. Up / Down move a modifier, and **To Mesh** converts the curve to a mesh.

## 0.54.0: Rectangle curve: sharp corners, G1/G2 rounding, pick the corners
- **The Rectangle curve starts with sharp corners.**
- **In its balloon:**
  - Corner Radius.
  - Blend: G1 · Round (circular arc) or G2 · Smooth, a curvature-continuous corner that flows out of the sides with no visible seam.
  - Corner Segs.
  - One switch per corner (↖ ↗ ↙ ↘), to round just one, two, three or all four.
- The same options are in the sidebar (N) under Corners.

## 0.53.1: Extrude knows what you're extruding
- **Extrude follows the select mode:**
  - Face mode extrudes faces (out from the surface).
  - Edge mode extrudes edges, straight up, even when the selected edges outline a whole face.
  - Vertex mode extrudes vertices, straight up.
  - With several modes on, it takes faces, then edges, then vertices.
- **The step says what it did** (Extrude Edges, Extrude Vertices). Its balloon lets you switch between faces, edges and vertices, and change the direction.
- **Extrude is now in the right-click ring for edges and for vertices** (Shift + right-click). In the edge ring it takes Bevel Weight's place; in the vertex ring, Origin Here's.

## 0.53.0: Extrude edges straight up; delete History steps easily
- **Extrude has a Direction:** Normal, X, Y or Z (world axes, also on rotated parts). You can change it any time in the step's balloon.
- **Extruding edges now goes straight up (Z) by default:** it used to go diagonally, out from both faces. Upright edges still go out from the surface. Faces still extrude out from the surface.
- **Deleting a History step:**
  - Hover a step and click its × (or select it and click the ×).
  - Or right-click the step, or press Del (or X) with the mouse over it.
  - The part rebuilds without that step.
- **The Delete / Up / Down / Copy buttons** tell you to pick a step first when none is picked, instead of doing nothing.

## 0.52.1: The ring menu in the Orbit style
- **Round buttons evenly on a circle around the click:** each mode has its picture and its name underneath. The one you point at grows and fills with its colour, and a line points to it from the click.
- **Tools ring (Shift + right-click):** each button shows the tool's initials, with the full name under it.

## 0.52.0: Align & Spread; the new ring menu
- **ALIGN row:**
  - X, Y and Z line the selected parts up side to side, front to back (depth) and up and down, on the active part.
  - Min / Mid / Max chooses which sides line up: the low sides, the centres or the high sides.
  - Click an axis again to undo it.
- **SPREAD row:**
  - X, Y or Z lays the selected parts in a row along that axis.
  - Drag the Gap value to set the space between them, live. Ctrl gives fine steps, Shift snaps to 5 cm steps, and a double-click sets it to 0.
- **↻ puts the parts back** where they were before. Aligning and spreading always start from where the parts were, so you can mix them and change your mind freely. Selecting other parts, or moving one by hand, starts afresh.
- **The right-click ring is now a ring:**
  - Eight equal slices around the click; the one you point at lights up in its colour.
  - Each slice has its mode's picture, and the part's name is in the middle.
  - The tools ring (Shift + right-click) has the same look.

## 0.51.1: SELECT row: pick only what you see
- **New SELECT row** under VIEW, with two choices:
  - **Visible only:** clicks and box select pick only the side you see.
  - **Through:** they go through the part and pick the back too.
- The choice holds in Solid and in Wire. Blender's Wire view had its own X-ray switched on by default, which is why selections there also grabbed faces at the back.
- The X-Ray button now shows and switches the X-ray that's really active for the current view (Wire's own one in Wire).

## 0.51.0: Compact Create; move windows freely; docking on the left works
- **Create is one continuous grid** (no group titles): 6 rows instead of 9, no half-empty rows. Tools with the same name in two groups are told apart (Spline Circle next to Circle), and group hints moved into the tools' tips.
- **Floating windows move freely:** drag them partly off the screen, even down low to tuck them away. A strip of the title always stays on screen so you can take them back. They still stay clear of the docked panel.
- **Docking to an edge now needs a short pause:** rest the mouse by an edge for about a third of a second to dock there. Passing by an edge no longer snaps the window onto it.
- **Docking on the left works:** the edges are measured from the view's visible edges (past the toolbar on the left, the sidebar on the right, the header on top), so the left edge can be reached even with the toolbar open.

## 0.50.0: Everything named Mako; updates no longer fail with "not found"
- **Every name is now Mako:** what Mako creates in the scene is named "Mako …": the studio collection (Mako Studio), rigs, terrains, cables, references, sim assets, modifiers and so on. Files made with older versions are renamed automatically when opened.
- **Updates can't hit "HTTP Error 404: Not Found" any more:**
  - The update file now points to each version's permanent zip on GitHub Releases.
  - If a download address is gone anyway, Mako reads the update file again and takes the newest, or the "latest" zip.

## 0.49.2: The panel comes back after an update
- After an update the panel could stay hidden until Mako was turned off and on.
  - Now, right after an update, the new version restarts the panel and redraws the 3D views for a few seconds.
  - The old version's event handler steps aside once it is unloaded.
- Loading is sturdier: a leftover from the old version, or one part failing, no longer stops the rest of Mako (and the panel) from loading.
- If something in the panel's drawing ever fails, it clears the short-lived extras (update card, small animations) and comes back on the next frame instead of staying gone.

## 0.49.1: Sections feel pulled loose
- **Dragging a section's title or tab past the panel's edge:** a small card of the section stretches after the mouse and fills in as you pull. About 48 px out, it comes loose.
- **When it comes loose:** the window springs from slightly smaller to its size with a little overshoot, and the spot it came from glows in the section's colour and closes up.
- **Carrying a window** gives it a deeper, softer shadow, as if lifted. Pulling a section off an edge bar uses the same effects.

## 0.49.0: Floating windows and edge bars, tested and polished
- **Edge bars never cut tools off:** a long section, or several sections on one edge, wraps into another column or row. Before, the tools past the screen were missing, and a second section on the same edge could vanish completely. Each section starts its own line.
- **Floating windows stay whole on screen and clear of the panel:** a window taller than the view keeps its title in place and scrolls its tools with the mouse wheel, with a slim scroll bar.
- **Pulling a bar off near a corner** no longer docks it straight onto the neighbouring edge: no docking until the window has moved well away.
- **Tucked panel:** a bar on the panel's side no longer covers the small tab.
- **Tooltips** of edge bars and floating windows appear right beside them, not by the panel.
- **Clicking the tab of a section that's out** (floating or on an edge) makes its window or bar pulse, so it's easy to find.
- **Float on a section that's on an edge** moves it, instead of leaving a copy on the edge.

## 0.48.2: Fix: Display on an edge froze the panel
- Docking the Display section to an edge stopped the whole panel from drawing (some of its buttons have no icon), so nothing could be clicked. Fixed: buttons without an icon show their initials.

## 0.48.1: The balloon fades out softly after ✓
- After ✓ (or a click away), the settings balloon fades out over about a quarter of a second, settling slightly smaller and lower, instead of vanishing at once.

## 0.48.0: Modifiers in the History; the tuck arrow is back
- **Modifiers show in the History,** after the steps (marked M, "live", in lilac). They work on the result of the steps.
  - Click one: its values (bevel width, subdivision levels, solidify thickness, array count…) appear in the balloon.
  - The eye turns it on and off in the viewport.
  - With a modifier selected, Up / Down move it in the stack, Copy duplicates it, Delete removes it, and Bake applies it to the mesh (the result is recorded as an edit step).
- **The panel's tuck arrow was missing** when no section was floating or on an edge: it was cut off when the panel was drawn. Fixed.

## 0.47.2: Easier to pull bars off the edges; reset button in the header; smoother tuck
- **Edge bars come off easily:** grab the bar anywhere (any tool or the space between them) and drag. It becomes a floating window and doesn't snap back onto the edge it came from.
- **Docking to an edge follows the mouse:** a window docks only when you bring the mouse close to an edge, so a tall window dropped low no longer sticks to the bottom by itself.
- **↻ Reset next to the update button** in the panel's header (moved from the foot of the tab column).
- **Smoother tuck:** the side arrow slides the whole panel out to its edge in one piece, then the small tab slips in. Opening it slides the panel back in.

## 0.47.1: Reset button on the tab column; Create back on top
- **↻ at the bottom of the tab column:** one click puts the panel back to its clean default: favorites, the Origin/Cursor/Mirror/Around/Apply/View rows and History, no section open, Create first, nothing floating or on an edge, docked right.
- **Tab order put back once**, so Create is on top again.
- **Dragging a section's title no longer reorders it by accident:** it has to be a clear up-or-down drag, and a sideways drag pulls the section out.

## 0.47.0: Drag sections in and out of the panel; reset the layout
- **Drag a section out:** drag its title or its tab out of the panel and it becomes a floating window under the mouse (the ⧉ button still works). A click on a tab still picks the section.
- **Drag it back in:** drop a floating window on the panel (the panel lights up) and the section goes back inside.
- **Reset Panel Layout** (Display, and Preferences): docked right, sections back in their original order with Create on top, nothing floating or on an edge, panel unfolded.

## 0.46.0: Dock sections to the view's edges; tuck the panel away
- **Sections on the edges:** drag a floating section window (its ⧉ button pops it out) to the left, right, top or bottom edge of the view. A cyan line shows the edge it will dock to. There it becomes a compact bar of icon tiles, like Blender's toolbar: vertical on the left / right, horizontal at the top / bottom. Several sections can share an edge, and bars make room for each other and for the docked panel.
  - Tools on a bar work like in the panel: click to run, hover for the tooltip, drag onto Favorites.
  - Drag a bar by its section icon to pull it off the edge (it becomes a floating window again). Double-click the icon to put the section back into the panel.
- **Tuck the panel away:** the slim arrow on the panel's inner edge folds the whole panel into a small tab with the Mako fin. Sections you took out (floating or on an edge) stay on screen. Click the tab to bring the panel back. N still hides everything.
- Floating windows and edge bars are kept in the preferences, so the layout comes back next time.
- Folding and unfolding glide like docking does.

## 0.45.0: The panel glides when it docks and undocks
- Docking or undocking (the dock button, Preferences, or dropping the panel on an edge) no longer jumps: the panel glides from where it was to its new place in 0.22 s, easing out at the end. While you drag it, it follows the mouse directly.

## 0.44.2: The floating panel keeps its size
- Moving the floating panel down made it shorter and shorter (it always reached to the bottom of the view). Now it keeps one size, 78 % of the view's height, wherever you put it, and stops at the bottom edge instead of shrinking.

## 0.44.1: No buttons lighting up while you move the panel
- While the panel was dragged, the last mouse position stayed inside it, so as the panel slid under the mouse its buttons lit up one after another, as if they were being selected. Hover and tooltips are now off during the drag.

## 0.44.0: Move the panel anywhere, dock it left or right
- **Floating now really floats:** drag the panel by its header (logo and name) and it stays where you let go. Before, "Floating" was a fixed spot by the navigation gizmo and couldn't be moved.
- **Drop it on an edge to dock it:** a cyan bar shows which side it will dock to while you drag near the left or right edge. On the left it sits next to the toolbar, full height. Dragging a docked panel by its header undocks it.
- The dock button switches between Docked and Floating as before. Preferences → Display → Panel Place now has Docked Right / Docked Left / Floating.
- The parameter balloons move to the panel's free side: right of it when it is docked left.

## 0.43.0: A compact update in the header; the logo swims right
- **Updating takes no extra space:** the big card is gone. While Mako updates, the line under the header fills up from the left in cyan while the logo's fin skims along it, leaving little ripples. The text under "Mako Mesh" says "Updating to 0.43.0 · 42%", then "Installing…", then "Updated to 0.43.0 ✓ settings kept" for a few seconds.
- **The logo faces right:** the fin's curved leading edge is now on the right and its tip leans back, so the shark swims forward (it looked like it was going in reverse). Same for the panel badge and the store icons (`branding/`).

## 0.42.0: Quad Draw 2 · strips, relax brush, loops, weld, live symmetry
- **Ctrl + drag** from a border edge lays a whole strip of quads, one every edge length, each stuck to the surface.
- **Shift + drag** is a relax brush (falloff to the rim): it evens out the quads under it and sticks them back to the surface. Shift + click still makes a quad from the 4 nearest points. **[ ]** change the brush size; the brush ring shows while Shift is held.
- **L** inserts an edge loop through the edge under the mouse, across the whole strip of quads, laid onto the surface.
- **Weld:** let go of a dragged vertex near another one and they become one.
- **X: live symmetry.** A mirror with clipping around the live part: draw one half and the other follows. Points near the middle snap exactly onto it so the halves join.
- The status bar lists every key. Vertices and edges are kept by index while dragging, so long drags keep working after each update.

## 0.41.0: Orbit, the new update animation
- While Mako updates, its card now shows **Orbit** (chosen from 5 concepts): a progress ring fills with the percentage in the middle, while a mako circles it clockwise, bent along the ring, leaving a cyan wake of soft dots.
- While installing, a bright arc runs round the ring. After the update, the ring is full with a ✓: "Mako updated · your settings were kept".
- The other concepts (Swim, Fin Wake, Top View, Bézier Fin) are kept as GIF generators in `tools/shark_anims.py`.

## 0.40.0: Balloons that confirm with ✓ or a click away
- **Part balloon (Cube, Cylinder…): ✓ button** next to minimise. A click on ✓, or a click anywhere in the 3D view outside the balloons, confirms the size and segments and hides the balloon. A click on the part brings it back.
- **Size and segments only until the first History step:** once a part has an Extrude, Inset, Bevel…, its balloon no longer offers size and segments (other settings, like its modifiers, stay).
- **Step balloon (Extrude…): a click away confirms.** Clicking in the 3D view outside the balloons lets the selected step go and its balloon closes. Clicking the step in the History brings it back.

## 0.39.0: Update button in the header, a swimming mako while it updates
- **Update button in the panel's header** (arrow into a tray, left of the dock button):
  - When a new Mako is out, the button lights up in cyan with a dot, and a click updates.
  - Otherwise a click checks now and says what it found ("Mako is up to date" or "… is available").
- **Updating doesn't freeze Blender:**
  - The download runs in the background with its progress.
  - Meanwhile a card shows a mako shark swimming in place, with speed lines rushing past and a soft trail.
  - Then it installs, and the new version loads without a restart.
- **Right after an update**, the new version shows the card once more: "Mako updated · <version> · your settings were kept".
- The Origin / Cursor icons of the Pivot bar are lilac, like the rest of the bar.
- "More settings in the sidebar ›" is gone from the section cards.

## 0.38.1: Origin and Cursor icons you can see
- The Origin / 3D Cursor icons (Pivot bar and Origin section) were thin, dark blue glyphs that almost vanished on the black panel. They are now bolder and a light ice blue, and the ones that can't run right now are a little less faded.

## 0.38.0: New duotone icons for the sculpt brushes
- The 13 sculpt icons (Enter Sculpt and the 12 brushes) are redrawn in the duotone style the user chose: each one is a cut through the surface showing what the brush does to it (Grab pulls a peak up, Smooth turns a jagged edge into a wave, Crease sinks a V groove, Trim Plane slices the top at an angle…), with the material under the surface filled in an orange gradient.
- Bolder strokes (×1.4 over the concept sheet) so they read at the panel's 24 px.
- The generator is `tools/sculpt_icons.py` (`python3 tools/sculpt_icons.py write B`).

## 0.37.0: Automatic updates from GitHub, settings kept across updates
- **Updates from GitHub, built in.** Mako checks `https://kayquedeleonai-droid.github.io/makomesh-blender/index.json` when Blender starts (Blender's Allow Online Access must be on). When a newer version is there, a green banner appears in the panel: one click on **Update** downloads it, installs it and loads it in the same session, so Blender doesn't need a restart.
- **Your settings survive updates.** Favorites, section order, theme, shortcut choices and every preference are saved to `mako_settings.json` in Mako's own user folder, which updates don't touch. Mako saves them every 30 s when something changed, before each update and when it is turned off. When it starts with preferences that aren't the ones it saved last (a fresh install, or a reinstall after removing it), it puts them back.
- **Publishing is automatic.** In this repository, raising `version` in `modpro/blender_manifest.toml` and pushing to `main` builds the zip, creates the GitHub Release and publishes `index.json` on GitHub Pages (`.github/workflows/publish.yml`).
- The same address also works as a Blender extension repository: Preferences → Get Extensions → Repositories → + → Add Remote Repository.

## 0.36.1: Readable Pivot bar labels
- The Pivot bar's row labels and unselected options use the same grey as the tool names.

## 0.36.0: Mako themes, Smooth Subdivide in the History, Symmetry in the Pivot bar
- 6 dark monochrome themes for the whole of Blender (Mako Mono, Obsidian, Graphite, Smoke, Steel, Ink); the Mako panel follows the chosen theme.
- Smooth Subdivide (Catmull-Clark) as a History step: Levels, Smoothness, Keep Sharp Edges, Shade Smooth, editable per part.
- Symmetry moved into the Pivot bar (Mirror X/Y/Z, Bisect, Flip, Around: Local / World / Cursor / Active).

## 0.35.x: Favorites
- Drag any tool onto Favorites, reorder them by dragging, save and load them to a file.
- Remove a favorite with its ×, a right-click, dragging it off the row, or Ctrl+click. Messages are cyan.

## 0.34.0: Section tabs in a column on the side

## 0.33.x: Pick your sections, reorder them, float them; Pivot bar (Origin, Cursor, Mirror, Apply, View)

## 0.32.x and earlier
- Fast GPU-drawn panel with frame cache, G2 corners everywhere, Panel Lines, History balloons, booleans, rig, nature, simulation, library and much more. The full history is kept in the project notes.
