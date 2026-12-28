"""Contact sheet at the tooltip's size: one row per clip, frames 0, 3, 5, 8, 11 at full 240×150 (the tooltip
shows 224×140), the key above. python3 contact_full.py <dir> <out.png> key1 key2 ..."""
import sys, os
from PIL import Image, ImageDraw
src, out, keys = sys.argv[1], sys.argv[2], sys.argv[3:]
FW, FH, LAB = 240, 150, 16
idx = [0, 3, 5, 8, 11]
sheet = Image.new("RGB", (len(idx) * (FW + 4), len(keys) * (FH + LAB + 4)), (30, 30, 34))
d = ImageDraw.Draw(sheet)
for r, k in enumerate(keys):
    im = Image.open(os.path.join(src, k + ".png")).convert("RGB")
    n = max(1, round(im.width / FW))
    y = r * (FH + LAB + 4)
    d.text((4, y + 2), f"{k}  ({n} fr, {os.path.getsize(os.path.join(src, k + '.png')) // 1024} KB)", fill=(230, 230, 230))
    for c, i in enumerate(idx):
        i = min(i, n - 1)
        sheet.paste(im.crop((i * FW, 0, (i + 1) * FW, FH)), (c * (FW + 4), y + LAB))
sheet.save(out)
print(out, len(keys))
