"""Regenerate the offline Windows application icon assets (Pillow required)."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend" / "icons"
SIZES = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
NAVY, WHITE, CYAN = "#15384b", "#e9f4f9", "#5ed4db"

def icon(kind):
    # Draw simple high-contrast marks at 8x their logical 64px size.
    scale = 8
    im = Image.new("RGBA", (64*scale, 64*scale))
    d = ImageDraw.Draw(im)
    def coords(v): return tuple(round(x*scale) for x in v)
    def rect(v, r=0, fill=WHITE, outline=None, width=1):
        d.rounded_rectangle(coords(v), radius=r*scale, fill=fill, outline=outline, width=width*scale)
    def line(v, color=WHITE, width=4): d.line(coords(v), fill=color, width=width*scale, joint="curve")
    def circle(v, color=WHITE): d.ellipse(coords(v), fill=color)
    rect((2,2,62,62),13,NAVY)
    if kind=="dashboard":
        line((11,16,11,51,53,51,53,16))
        rect((11,22,21,41),2);rect((43,22,53,41),2)
        line((21,31,28,31));line((36,31,43,31));line((27,24,27,39));line((37,24,37,39))
        rect((30,25,34,38),2,CYAN);line((32,41,32,51),CYAN)
    elif kind=="report_viewer":
        rect((15,9,49,55),4,WHITE);rect((21,15,43,49),1,NAVY)
        for y in (23,30,37): line((25,y,39,y),WHITE,3)
        line((25,45,30,49,41,39),CYAN,3)
    elif kind=="data_viewer":
        line((12,12,12,51,53,51),WHITE,4)
        line((16,37,22,37,27,21,34,43,40,29,47,35,53,18),CYAN,4)
        circle((48,13,56,21),WHITE)
    elif kind=="user_manager":
        circle((23,9,41,27));rect((17,31,47,52),9)
        circle((42,36,56,50),CYAN);line((49,39,49,47),NAVY,3);line((45,43,53,43),NAVY,3)
    elif kind=="backup":
        rect((12,13,52,48),5,WHITE);rect((17,18,47,38),2,NAVY)
        circle((19,41,24,46),CYAN);line((32,21,32,34),CYAN,4);line((25,28,32,35,39,28),CYAN,4)
        line((20,54,44,54),CYAN,4)
    elif kind=="setup":
        rect((13,15,51,51),5,WHITE);rect((18,20,46,45),2,NAVY)
        line((32,9,32,34),CYAN,5);line((23,26,32,35,41,26),CYAN,5)
        line((22,40,42,40),WHITE,3)
    elif kind=="virtual_plc":
        rect((10,14,54,49),4,WHITE)
        for x in (15,25,35,45):
            rect((x,19,x+5,44),1,NAVY);circle((x,21,x+5,26),CYAN)
        line((18,53,46,53),CYAN,4)
    else: raise ValueError(kind)
    return im.resize((256,256),Image.Resampling.LANCZOS)

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    for kind in ("dashboard","report_viewer","data_viewer","user_manager","backup","setup","virtual_plc"):
        im=icon(kind)
        im.save(OUT/(kind+".ico"),sizes=SIZES)
        if kind=="virtual_plc":im.save(OUT/(kind+".png"))

if __name__=="__main__":main()
