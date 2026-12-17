"""Recognize bearing press report labels without guessing by address."""
import re

def normal(value):
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")

def report_binding(name):
    n=normal(name).removeprefix("rp_").replace("prssing","pressing")
    if n in ("overall_result","over_all_result","test_result","press_result"):return "overall_result"
    for side in ("lh","rh"):
        for name, suffix in (
            ("press_load","press_load"),("pressing_load","press_load"),("load","press_load"),
            ("press_position","press_position"),("pressing_position","press_position"),
            ("press_distance","press_position"),("pressing_distance","press_position"),("position","press_position"),
            ("pressing_result","result"),("press_result","result"),("result","result"),
            ("position_result","position_result"),("press_position_result","position_result"),
            ("pressing_position_result","position_result"),("distance_result","position_result"),
            ("press_distance_result","position_result"),("pressing_distance_result","position_result")):
            if n==side+"_"+name:return side+"_"+suffix
    return ""

