---
title: History
slug: history
group: Modeling
cat: history
summary: Every Edit Mode action you take through Mako becomes a step kept in the part. Change any step and the part rebuilds from its base — the same History always gives the same mesh.
---

## What a step is

A **step** is one action — Extrude, Smart Inset, Bevel, Flatten, Bridge, Boolean Cleanup, Sharpen… — with its values and the selection it was applied to. Steps are kept **in the part** (they save with the .blend). Change a step's values and the part rebuilds from its base; only that step and the ones after it run again, so dragging a value on a long History stays fast.

Mako remembers the part as it was before every step it rebuilt (in memory, up to a few hundred MB, oldest first out). Going back to values you had before — dragging a value back, turning a step off and on again, the ghost preview, the timeline — comes straight from that memory.

On a heavy part, dragging a value of an **early** step shows the part **only up to that step** while the mouse moves (the rest of the part stays as a faint wire ghost, and a label says *Showing up to step 3 · release to rebuild the 27 steps after it*). When you let go, the steps after it are rebuilt once. Light parts stay fully live.

Rebuilds are repeatable: the same History always gives the same mesh.

## The History card

Click the **History** bar at the bottom of the panel to open the card. Rows are the steps, newest at the bottom; the part's modifiers follow, marked **M**.

<div class="row2" markdown="1">

![The History bar, closed.](img/panel/panel_black.png "Closed: the bar shows the last step and a dot per step."){.narrow}

![The History card, open.](img/panel/history_card.png "Open: steps, modifiers (M), the toolbar and Delete History."){.narrow}

</div>

| Do this | How |
|---|---|
| Change a step | Click it: its values open in the **balloon** next to the part |
| Preview a step | Hover it: a ghost shows the part as it was right after that step |
| Turn it off | Its eye |
| Delete it | Its **×** (shows on hover) · [[Del]] or [[X]] over it |
| Pick several steps | [[Ctrl]]-click adds or removes one, [[Shift]]-click picks a run. Picked rows get a blue bar |
| More options | Right-click a step: Rename, Copy Steps, Paste Steps, Save as Recipe, Bake up to Here, Unlock… |
| Play the History | **▶** on the timeline under the card's title, or drag on it (see below) |
| Reorder | Drag the row by its grip, or **Move Up** / **Move Down** in the toolbar |
| Repeat it | **Copy** in the toolbar |
| Put it on other parts | Select them, make this part active, then **Copy to selected** |
| Keep a hand edit as a step | **Record** turns what you did by hand into a step |
| Bake and clear | **Delete History** bakes what you see into the mesh (steps, cuts, stencils, modifiers) and clears the list. Hidden modifiers and rigs stay. It asks once more: click again within five seconds. |

For a modifier row, Up / Down / Copy / Delete act on the modifier, its eye hides it, and **Apply** makes it part of the mesh.

![History preview: a ghost of the part at step 2 of 3.](img/ui/histpreview.png "Hovering a step: the part as it was right after it (here, step 2 of 3 · Inset).")

## Cuts and stencils

Every cut and every stencil is a step too, red for cuts and green for stencils. Click it to change its **depth**, **bevel**, **size** and **tone**, and the **rounding** of the edges it left. Stencils also have **Around** and **Mirror**.

A cut starts as a **live cut**: it stays at the end of the History and follows its cutter. Turn on **In Mesh** in its step, or move it above another step, and it is made in the mesh at that place: extrudes and bevels after it can then work on its faces. Deleting the step takes the cutter away with it.

## The timeline

The thin strip under the card's title is the History as a film: one notch per step, the dot is *now*.

- **Drag on it:** the part is shown as it was after each step, in clay, with its edges. The real part is hidden while you hold the mouse and comes back when you let go — nothing is changed.
- **▶** plays the whole film once (about a quarter of a second per step) and comes back to now. Click again or [[Esc]] to stop.
- **Right-click** the strip › **Export Timelapse (MP4)…** saves the film as a video from the current view (1280 × 720, 1920 × 1080 or square). It is drawn by Mako itself, not rendered, so it takes seconds. *Keep PNG Frames* also saves one picture per step.

The first time you touch the strip on a heavy part, its states are made in the background (the strip fills from the left); after that, scrubbing costs nothing. The timeline plays in Object Mode.

## Copy and paste steps

1. Pick the steps on one part (click, [[Ctrl]]-click, [[Shift]]-click).
2. **Copy Steps** — right-click a step, or [[Ctrl+C]] with the mouse over the card.
3. Select the parts that should get them (as many as you like; a part without History gets one).
4. **Paste Steps** — right-click, or [[Ctrl+V]] over the card.

Each step is found on the other part by its place on the part, like **Copy to selected**. Hand edits stay on their part: they are left out (the message says so).

If a step's place isn't on a part (a bevel on edges that part doesn't have), that step is **skipped** and the message names it: *Pasted 3 of 4 steps on 2 parts · Bevel didn't fit on Crate.002*. To keep it instead, open **Adjust Last Operation** ([[F9]]) and set **If a step doesn't fit** to **Keep it (red, to fix)**: the step stays, drawn red, so you can change its values or delete it.

## Shared steps

**Paste Linked** ([[Ctrl+Shift+V]], or the step menu) pastes the steps **shared**: change the values of a shared step on any part — or turn it off — and it changes on all of them. One [[Ctrl+Z]] undoes it on all of them.

- A shared step shows a **chain** and the number of parts that share it. When you pick it, a strip under the steps says **Shared by 3 parts · Unlink**; its tooltip names the parts.
- Only the **values** and **on / off** are shared. Each part keeps its own selection (the faces or edges it was applied to) and its own step name.
- **Unlink** makes the step this part's own (same values, no longer shared). The step menu also has **Select Parts Sharing It**.
- [[Shift+D]] a part with shared steps: the copy shares them too. **Duplicate** a step inside a part: the copy is not shared.
- Delete a part that shares a step: the others go on sharing it. When only one is left, it is a plain step again.

## Recipes

A **recipe** is a list of steps with a name, kept outside your .blend files (beside Mako's settings, so updating Mako keeps them).

- **Save:** pick the steps › right-click › **Save as Recipe…** › name it.
- **Apply:** select parts › right-click a step › **Apply Recipe…**, or [[F3]] *Apply Recipe*, or click the recipe's tile in **Library › My Kits**. Options: **Fit to Part Size** (distances follow the part's size against the part the recipe was saved from), **Linked** (the steps come in shared, see above), **If a step doesn't fit**.
- The applied steps are ordinary steps: their values are in the balloon.
- **Export Recipe / Import Recipe** ([[F3]]) write and read a `.makorecipe.json` file to share it. **Delete Recipe** removes one.

## Keys

| Keys | |
|---|---|
| [[E]] | Extrude as a step (follows the select mode: faces out, edges and vertices straight up) {op=modpro.step_drag key="E"} |
| [[I]] | Smart Inset as a step {op=modpro.step_drag key="I"} |
| [[Ctrl+B]] | Bevel as a step {op=modpro.step_drag key="Ctrl+B"} |
| [[H]] | Hide / show the balloons — only with **H hides/shows the balloons** on in Preferences |
| [[Ctrl+C]] / [[Ctrl+V]] | With the mouse over the History card: Copy Steps / Paste Steps |
| [[Ctrl+Shift+V]] | Over the card: Paste Linked (shared steps) |

*Preferences › E / I / Ctrl+B make History steps* turns the first three off. With Maya-style keys on, the extrude step is [[Ctrl+E]].

## Hand edits

You can still model by hand between steps. Mako records it:

- Moving vertices becomes **Manual edit (position)**.
- Applying location, rotation or scale becomes its own step, such as **Apply Scale**. The steps before it stay editable.
- Seams, sharp edges, creases, bevel weights and smooth shading become **Manual edit (marks)**.
- A topology change made with Blender's tools (delete, knife, loop cut…) becomes a new base: the steps before it are **locked**. A lock and a divider show it, and a chip offers **Unlock**. Steps can't be moved across a lock.

:::warn title="A step drawn in red"
It was skipped because the selection it needs couldn't be found any more (usually after a topology change before it). Click it to see the message; change or delete it. Its tag tells which: **not found** (its faces or edges are gone) or **failed** (they were found, but the tool didn't work after an earlier change, e.g. an Inset that no longer fits).
:::

## Copies and linked parts

[[Shift+D]] copies get their own History. [[Alt+D]] linked duplicates share one History, like instances: change a step on one and all of them follow. To share only some steps between different parts, use **shared steps** (above).

## How to…

**Try a deeper extrude without redoing the rest.** Click the Extrude step, drag its Distance in the balloon. Everything after it rebuilds.

**Find where a part went wrong.** Hover the steps from the top: the ghost shows each state.

**Give the same detail to five parts.** Model it on one part, select the other four, then the first one last (active), pick the step and press **Copy to selected**. For several steps: pick them, [[Ctrl+C]], select the parts, [[Ctrl+V]].

**Tune one detail on ten crates at once.** Paste the steps **linked** ([[Ctrl+Shift+V]]). Now drag the value on any crate: all ten follow.

**Reuse your favorite edge treatment.** Pick its steps › **Save as Recipe…**. In any file, select parts and click the recipe in **Library › My Kits**.

**Show how you built it.** Right-click the timeline › **Export Timelapse (MP4)…**.

**Finish a part for export.** **Delete History** when you're done — or keep it: exports apply modifiers in the file only, and the History stays in your .blend.
