---
title: Troubleshooting & FAQ
slug: troubleshooting
group: Reference
cat: brand
summary: Quick answers to the questions people ask most, how to report a bug, and how to send us feedback.
---

## The panel

**I don't see the Mako panel.** Press [[Ctrl+Alt+Shift+Space]] over the 3D view. If the view is very small, the panel gives way to a small tab on the edge — click it, or make the view bigger.

**[[N]] doesn't show the panel any more.** Since 0.70, [[N]] is Blender's sidebar again by default. Turn on **N key shows / hides the Mako panel** in [Preferences](preferences.html).

**The panel looks wrong on my graphics card.** Turn off **Fast panel drawing** in Preferences (it reuses a cached picture of the panel).

**A tile is grey.** It can't run right now: it needs a selection, Edit Mode, or a second part. Hover it — the tip line says why.

**I pulled sections out and lost them.** *More › Display › Reset Layout*.

## Keys

**My number keys run favorites instead of switching select modes.** In Edit Mode, [[1]] [[2]] [[3]] stay vertex / edge / face unless **Favorites take 1/2/3 in Edit Mode** is on. Choose *Alt+1–8* or *Only over the panel* under **Favorite keys** if you want plain number keys back everywhere.

**Right-click opens a ring instead of Blender's menu.** That's the **Maya-style right-click menu** (on by default). The ring has a **Blender Menu** item; turn the option off in Preferences to get Blender's menu on [[RMB]].

**[[E]] / [[I]] / [[Ctrl+B]] don't behave like Blender's.** They make [History](history.html) steps. Turn off **E / I / Ctrl+B make History steps** to give them back to Blender.

**[[E]] rotates.** Maya-style keys are on: the extrude step is [[Ctrl+E]]. Click **Maya Keys** again to revert.

## Modeling

**A History step is red.** Its selection couldn't be found after an earlier change. Click it to see the message, then change or delete it. See [History](history.html#hand-edits).

**Cuts are slow.** Turn on **Fast booleans (Manifold)** in Preferences (closed meshes only; on curved parts it can leave thin slivers — run [Boolean Cleanup](cuts.html#tool-boolean_cleanup)).

**Bevels look wrong after scaling.** Apply the scale (**Apply › S**). **Scale Check** finds parts with unapplied or mirrored scale.

**Auto Quads says it can't run.** It names the reason — usually a non-closed mesh it couldn't repair. Fix the hole it points to, or run it on a closed copy.

## Updates

**No update banner appears.** Mako only checks with Blender's *Allow Online Access* on (*Preferences › System › Network*). You can also install a newer zip over the old one at any time: settings are kept.

## Report a bug

:::tool modpro.bug_report
Set a **Support e-mail** in *Preferences › Updates & Help* to send it there; empty, the report's folder opens instead.
:::

## Send feedback

:::tool modpro.feedback
#### What you can send
**Bug**, **Idea**, **Something confusing** or **Praise**, with a message, your e-mail if you want an answer, and **Attach system info** (on by default; the dialog lists the exact lines).

#### Privacy first
- Nothing is ever sent by Mako itself. **Open GitHub issue** (the dialog's main button) opens a pre-filled issue page in your browser — you review and submit it there (a free GitHub account is needed). **Copy to clipboard** copies the text. **Email** opens your mail app (only when a support address is set).
- The system info is optional, and the dialog shows exactly the lines that would be included: no file paths, names, user or scene data.
- **Save a screenshot of the 3D view** saves a picture of the 3D view on your computer only; attach it yourself if you want.
:::

:::note title="Where is it?"
**Send Feedback** is in *More › Display › Help & Updates* and in the command palette (“feedback”).
:::
