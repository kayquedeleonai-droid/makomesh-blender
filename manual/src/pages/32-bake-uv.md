---
title: Bake & UV
slug: bake-uv
group: Pipeline
cat: finish
summary: Seams where a texture artist would put them, even texel density, and normal / AO maps baked from your sculpt onto the retopo — each in one click.
---

The UV and bake tools are the **UV & bake** family of the **Finish** tab: **Auto Seams**, **Auto UV**, **Smart UV**, **Box UV**, **UV Checker**, **Bake to Low** and **Bake Live**.

## UVs

:::tool modpro.auto_seams_uv
:::

:::tool modpro.auto_uv method=AUTO
**Smart UV** and **Box UV** use Blender's Smart UV Project and box mapping with the same density and packing. All selected parts share one layout, so a 1 m wall and a 10 cm bolt get the same texture detail.
:::

:::tool modpro.uv_checker
:::

## Baking

:::tool modpro.bake_from_live
#### Steps
1. Make the sculpt **Live** ([Make Live](retopo.html#tool-make_live)) and select the retopo part.
2. **Bake from Live**. UVs are made if the part has none, the cage distance is measured, and the images are saved next to the .blend and shown on the part with a preview material.
:::

:::tool modpro.bake
:::

:::tool modpro.studio look=GREY title="Studio Light"
**Studio Grey**, **Studio Dark** and **Studio White** (*Display › Studio light*) set product-photo lighting for checking a bake or making a store image.
:::

## Every UV & Bake tool

:::tools section=acabamento groups="UV & bake"
