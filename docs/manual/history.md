# History

Every geometry action you take in Edit Mode through Mako becomes a **step** kept in the part: the action, its values and where it was applied. Change any step and the part rebuilds from its base. Rebuilds are repeatable — the same History always gives the same mesh.

## The History card

Open the History bar at the bottom of the panel. Each row is a step (modifiers follow, marked **M**).

| Action | How |
|---|---|
| Change a step | Click it: its values open in the balloon next to the part |
| Turn it off | The eye |
| Delete it | Its × · RMB · **Del** / **X** over it |
| Reorder | Up / Down (not across a lock) |
| Copy to other parts | *To Sel.* copies the active step to the selected parts |
| Preview a step | Hover it: a ghost shows the part as it was right after that step |
| Delete History | Bake the result and clear the steps |

## Keys

| Keys | |
|---|---|
| **E** | Extrude as a step (follows the select mode) |
| **I** | Smart Inset as a step |
| **Ctrl+B** | Bevel as a step |
| **H** | Hide / show the balloons (option) |

*Preferences › Mako › Keys › E / I / Ctrl+B make History steps* turns these off.

## Hand edits

Moving vertices by hand is recorded as **Manual edit (position)**. Seams, sharp edges, creases, bevel weights and smooth shading become **Manual edit (marks)**. A topology change by hand (delete, knife, loop cut) becomes **Manual edit (topology)**, a new base: the steps before it are **locked** (a lock and a divider show it; their preview says "locked").

## Linked parts

Shift+D copies get their own History. Alt+D (linked) duplicates share one History, like Maya instances.

## How to…

**Try a deeper extrude without redoing the rest.** Click the Extrude step › drag Distance. Only that step and the ones after it rerun (10–30× faster on long Histories).

**Find where a part went wrong.** Hover the steps from the top: the ghost shows each state. A step drawn in red was skipped because its selection couldn't be found.
