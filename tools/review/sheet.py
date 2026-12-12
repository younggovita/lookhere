"""Contact sheet of a built copy's pasted images, to compare with the ground truth in one look.

    python -I tools\\review\\sheet.py <built_copy> <out.jpg> [--cols N] [--width W]

Reads paste.json's files (in paste order), tiles them with their file names, writes <out.jpg> (put it in temp:
the frames show the recorder's own screen, so the sheet must never be committed). Also prints, for every pair
of pasted images, whether notes.same_screen calls them the same screen.
"""
import json
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opt = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    rec, out = os.path.abspath(args[0]), os.path.abspath(args[1])
    cols, w = int(opt.get("cols", 3)), int(opt.get("width", 800))
    files = [f for f in json.load(open(os.path.join(rec, "paste.json"), encoding="utf-8"))["files"]
             if f.lower().endswith((".jpg", ".png"))]
    if not files:
        sys.exit("no images in paste.json")
    tiles = []
    for f in files:
        im = Image.open(os.path.join(rec, f)).convert("RGB")
        im = im.resize((w, max(1, round(im.height * w / im.width))))
        ImageDraw.Draw(im).text((6, im.height - 14), "%s  %dx%d" % (f, *Image.open(os.path.join(rec, f)).size), fill=(255, 0, 255))
        tiles.append(im)
    h = max(t.height for t in tiles)
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w, rows * h), (30, 30, 30))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * w, (i // cols) * h))
    sheet.save(out, quality=85)
    print("sheet: %s (%d images)" % (out, len(files)))
    try:
        import notes
        sigs = [notes.signature(os.path.join(rec, f)) for f in files]
        same = [(files[i], files[j]) for i in range(len(files)) for j in range(i + 1, len(files))
                if sigs[i] is not None and sigs[j] is not None and notes.same_screen(sigs[i], sigs[j])]
        print("same-screen pairs among pasted images: %d %s" % (len(same), same))
    except Exception as e:  # the signature helpers changed: the sheet is still made
        print("same-screen check skipped: %r" % e)


if __name__ == "__main__":
    main()
