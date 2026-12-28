---
title: History
slug: history
group: Modeling
cat: history
summary: Every Edit Mode action you take through Mako becomes a step kept in the part. Change any step and the part rebuilds from its base — the same History always gives the same mesh.
---

## What a step is

A **step** is one action — Extrude, Smart Inset, Bevel, Flatten, Bridge, Boolean Cleanup, Sharpen… — with its values and the selection it was applied to. Steps are kept **in the part** (they save with the .blend). Change a step's values and the part rebuilds from its base; only that step and the ones after it run again, so dragging a value on a long History stays fast.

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
| More options | Right-click a step: Rename, Bake up to Here, Unlock… |
| Reorder | Drag the row by its grip, or **Move Up** / **Move Down** in the toolbar |
| Repeat it | **Copy** in the toolbar |
| Put it on other parts | Select them, make this part active, then **Copy to selected** |
| Keep a hand edit as a step | **Record** turns what you did by hand into a step |
| Bake and clear | **Delete History** keeps the mesh as it is and clears the steps. It asks once more: click again within five seconds. |

For a modifier row, Up / Down / Copy / Delete act on the modifier, its eye hides it, and **Apply** makes it part of the mesh.

![History preview: a ghost of the part at step 2 of 3.](img/ui/histpreview.png "Hovering a step: the part as it was right after it (here, step 2 of 3 · Inset).")

## Keys

| Keys | |
|---|---|
| [[E]] | Extrude as a step (follows the select mode: faces out, edges and vertices straight up) {op=modpro.step_drag key="E"} |
| [[I]] | Smart Inset as a step {op=modpro.step_drag key="I"} |
| [[Ctrl+B]] | Bevel as a step {op=modpro.step_drag key="Ctrl+B"} |
| [[H]] | Hide / show the balloons — only with **H hides/shows the balloons** on in Preferences |

*Preferences › E / I / Ctrl+B make History steps* turns the first three off. With Maya-style keys on, the extrude step is [[Ctrl+E]].

## Hand edits

You can still model by hand between steps. Mako records it:

- Moving vertices becomes **Manual edit (position)**.
- Seams, sharp edges, creases, bevel weights and smooth shading become **Manual edit (marks)**.
- A topology change made with Blender's tools (delete, knife, loop cut…) becomes a new base: the steps before it are **locked**. A lock and a divider show it, and a chip offers **Unlock**. Steps can't be moved across a lock.

:::warn title="A step drawn in red"
It was skipped because the selection it needs couldn't be found any more (usually after a topology change before it). Click it to see the message; change or delete it. Its tag tells which: **not found** (its faces or edges are gone) or **failed** (they were found, but the tool didn't work after an earlier change, e.g. an Inset that no longer fits).
:::

## Copies and linked parts

[[Shift+D]] copies get their own History. [[Alt+D]] linked duplicates share one History, like instances: change a step on one and all of them follow.

## How to…

**Try a deeper extrude without redoing the rest.** Click the Extrude step, drag its Distance in the balloon. Everything after it rebuilds.

**Find where a part went wrong.** Hover the steps from the top: the ghost shows each state.

**Give the same detail to five parts.** Model it on one part, select the other four, then the first one last (active), pick the step and press **Copy to selected**.

**Finish a part for export.** **Delete History** when you're done — or keep it: exports apply modifiers in the file only, and the History stays in your .blend.
