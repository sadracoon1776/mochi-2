"""Render original MOCHI shortcut icons locally (development only).

No image/model downloads, system fonts, or runtime imaging dependency.
Pillow is needed only to regenerate the checked-in ICO assets.
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / "MOCHI 2.0" / "icons"
SIZES = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
SCALE = 4
N = 256 * SCALE


def create(kind):
    im = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    def rect(box, radius, fill, outline=None, width=1):
        d.rounded_rectangle(tuple(i*SCALE for i in box), radius*SCALE,
                            fill=fill, outline=outline, width=width*SCALE)
    def ellipse(box, fill):
        d.ellipse(tuple(i*SCALE for i in box), fill=fill)
    def polygon(points, fill):
        d.polygon([(x*SCALE, y*SCALE) for x,y in points], fill=fill)
    def line(points, fill, width):
        d.line([(x*SCALE, y*SCALE) for x,y in points], fill=fill,
               width=width*SCALE, joint="curve")

    pale = "#F9EBF8"
    plum = "#31253F"
    rect((9, 9, 247, 247), 53, "#59456F", "#ECC7EB", 7)
    # Rounded mochi face with simple ears, no text that would disappear at 16px.
    ellipse((43, 36, 104, 110), pale)
    ellipse((151, 36, 212, 110), pale)
    ellipse((33, 67, 222, 207), pale)
    ellipse((71, 108, 94, 134), plum)
    ellipse((162, 108, 185, 134), plum)
    ellipse((55, 139, 87, 154), "#E9A8C9")
    ellipse((170, 139, 202, 154), "#E9A8C9")
    line([(112, 137),(128, 148),(144, 137)], plum, 7)
    if kind == "mochi":
        ellipse((112, 12, 145, 45), "#F3D17B")
    else:
        # Same mascot, distinct lower-right badge shape and color; no reliance
        # on color alone. Play triangle is Run, bold U is Updater.
        badge = "#087F77" if kind == "run" else "#325CA8"
        ellipse((138, 138, 246, 246), pale)
        ellipse((145, 145, 239, 239), badge)
        if kind == "run":
            polygon([(178, 164), (178, 220), (218, 192)], "#FFFFFF")
        else:
            # Font-independent uppercase U; keep a thick stroke visible at
            # taskbar sizes and enough contrast against the blue circle.
            line([(171,169),(171,196),(174,207),(181,214),(192,217),
                  (203,214),(210,207),(213,196),(213,169)], "#FFFFFF", 13)
    return im.resize((256, 256), Image.Resampling.LANCZOS)


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    for kind in ("mochi", "run", "updater"):
        create(kind).save(ROOT / f"{kind}.ico", sizes=SIZES, format="ICO")


if __name__ == "__main__":
    main()
