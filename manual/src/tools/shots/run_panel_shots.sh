#!/bin/bash
# one process per shot (keeps memory low)
OUT=${1:-/tmp/mako-shots/panel}
NAMES="panel_black panel_graphite panel_abyss panel_1x tab_criar tab_curvas tab_deformar tab_cortes tab_medida tab_retopo tab_acabamento tab_origem tab_visual tab_criar_all tab_curvas_all tab_deformar_all tab_cortes_all tab_medida_all tab_retopo_all tab_acabamento_all tab_origem_all tab_visual_all history_card about_card drawer_origin drawer_cursor drawer_mirror drawer_apply drawer_view drawer_gizmo drawer_align tip_drawcutter tip_cube tab_editar_all drawer_flatten tab_editar tab_biblioteca tab_editar_all tab_biblioteca_all drawer_snap drawer_favsets drawer_lib_metal drawer_part_bolt_hex tab_alinhar tab_alinhar_all"
for n in $NAMES; do
  [ -f "$OUT/$n.png" ] && continue
  QA_ROOT=${QA_ROOT:-$(cd "$(dirname "$0")/../../../.." && pwd)} MAKO_TESTS=${MAKO_TESTS:-$QA_ROOT/tests} timeout 300 python3 -u $(dirname "$0")/panel_shots.py "$OUT" "$n" 2>&1 | grep -E "^shot|Error|Traceback" 
done
