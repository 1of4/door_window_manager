"""Erzeugt brand/icon.png (256 px) und brand/icon@2x.png (512 px).

Stil und Farben wie das Icon von CoverManager: flach, dunkelblauer Rahmen,
hellblaue Scheiben, gelber Akzent. Motiv: Fenster mit geöffnetem Flügel und
einer Glocke (Erinnerung).

Aufruf (braucht Pillow, z. B. aus dem Test-venv):
    python tools/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

NAVY = "#1E3A5F"
LIGHT = "#BFE3FF"
BLUE = "#3B82F6"
YELLOW = "#FABE32"

SCALE = 4  # mit vierfacher Größe zeichnen und verkleinern (Kantenglättung)
SIZE = 512
OUT = Path(__file__).resolve().parent.parent / "custom_components" / "door_window_manager" / "brand"


def s(*values: float) -> list[float]:
    return [v * SCALE for v in values]


def draw() -> Image.Image:
    img = Image.new("RGBA", (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Fensterrahmen
    d.rounded_rectangle(s(24, 32, 360, 448), radius=34 * SCALE, fill=NAVY)
    # Linker Flügel: zu
    d.rounded_rectangle(s(60, 68, 180, 412), radius=10 * SCALE, fill=LIGHT)
    # Rechte Öffnung: dahinter der Himmel
    d.rounded_rectangle(s(204, 68, 324, 412), radius=10 * SCALE, fill=BLUE)
    # Rechter Flügel nach innen geöffnet, Scharnier rechts: die freie Kante ist näher und höher
    d.polygon(s(324, 50, 470, 18, 470, 462, 324, 430), fill=NAVY)
    d.polygon(s(342, 74, 452, 50, 452, 430, 342, 406), fill=LIGHT)

    # Glocke auf gelbem Kreis
    cx, cy, k = 396, 396, 100 / 108
    d.ellipse(s(cx - 108 * k, cy - 108 * k, cx + 108 * k, cy + 108 * k), fill=NAVY)
    d.ellipse(s(cx - 90 * k, cy - 90 * k, cx + 90 * k, cy + 90 * k), fill=YELLOW)
    d.ellipse(s(cx - 9 * k, cy - 66 * k, cx + 9 * k, cy - 48 * k), fill=NAVY)  # Öse
    d.ellipse(s(cx - 40 * k, cy - 56 * k, cx + 40 * k, cy + 10 * k), fill=NAVY)  # Kuppel
    d.polygon(
        s(cx - 40 * k, cy - 22 * k, cx + 40 * k, cy - 22 * k, cx + 54 * k, cy + 30 * k, cx - 54 * k, cy + 30 * k),
        fill=NAVY,
    )
    d.rounded_rectangle(s(cx - 62 * k, cy + 24 * k, cx + 62 * k, cy + 40 * k), radius=8 * k * SCALE, fill=NAVY)
    d.ellipse(s(cx - 14 * k, cy + 38 * k, cx + 14 * k, cy + 62 * k), fill=NAVY)  # Klöppel
    return img


def main() -> None:
    OUT.mkdir(exist_ok=True)
    big = draw()
    big.resize((512, 512), Image.LANCZOS).save(OUT / "icon@2x.png", optimize=True)
    big.resize((256, 256), Image.LANCZOS).save(OUT / "icon.png", optimize=True)
    print(f"geschrieben: {OUT}")


if __name__ == "__main__":
    main()
