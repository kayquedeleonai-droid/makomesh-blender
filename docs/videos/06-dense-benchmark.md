# Video 6 — "Built for heavy meshes." (Dense-mesh benchmark) · 60 s

**Honesty rule:** only show numbers measured on the recording machine; print the machine spec on screen. Run each test 3× and show the median.

| Time | Shot | Voice-over / text |
|---|---|---|
| 0–6 s | Spec card: CPU, GPU, RAM, Blender 5.3.1, Mako version. | TEXT: "Real-time capture. No speed-up." |
| 6–18 s | Quad Draw hover on a 50k-vertex Live mesh: frame-time graph (overlay) stays flat; hovering vertices responds instantly. | VO: "Hover and pick use a cached projection — milliseconds, not quarter-seconds." |
| 18–30 s | A 30-step History: drag the last step's value; timer overlay shows rebuild time vs a full rebuild. | VO: "Dragging the last step reruns only what changed." |
| 30–40 s | Check Mesh on a 1M-face sculpt: time to report. | VO: "Check Mesh on a million faces: [measured time]." (say the real number, or cut the shot) |
| 40–50 s | Make Live on 400k faces (tint, no wireframe) vs forcing wireframe: viewport fps side by side. | VO: "Heavy sculpts stay smooth." |
| 50–56 s | Panel redraw: moving vertices doesn't rebuild the panel every frame (profiler overlay). | VO: "The panel stays out of your way." |
| 56–60 s | End card with "numbers measured on this machine". | |

**How to measure:** `time.perf_counter()` around the operator in a script run from the Text Editor; Blender's *Statistics* overlay for fps.
