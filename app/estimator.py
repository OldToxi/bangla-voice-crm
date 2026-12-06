"""Approximate cement / sand / aggregate estimator for common building work.

Standard rule-of-thumb method used on Bangladeshi sites. Results are
approximate; the site engineer must confirm.
"""

import math

CFT_TO_M3 = 0.0283168
BAG_M3 = 0.0347  # volume of one 50 kg bag (cement density ~1440 kg/m3)

DEFAULT_RATIOS = {
    "roof_slab": (1, 1.5, 3),
    "beam": (1, 1.5, 3),
    "column": (1, 1.5, 3),
    "lintel": (1, 1.5, 3),
    "foundation": (1, 2, 4),
    "floor_casting": (1, 2, 4),
    "plaster": (1, 4),
    "brick_work": (1, 6),
}
CONCRETE = {"roof_slab", "beam", "column", "lintel", "foundation", "floor_casting"}


def parse_ratio(ratio: str | None, work_type: str) -> tuple:
    if ratio:
        try:
            parts = tuple(float(x) for x in ratio.replace(" ", "").split(":"))
            if parts and parts[0] > 0:
                return parts
        except ValueError:
            pass
    return DEFAULT_RATIOS[work_type]


def estimate(work_type: str, length_ft: float, width_ft: float, thickness_inch: float,
             count: int = 1, ratio: str | None = None) -> dict:
    if work_type not in DEFAULT_RATIOS:
        return {"error": f"Unknown work type. Use one of: {', '.join(DEFAULT_RATIOS)}"}
    count = max(1, int(count or 1))
    r = parse_ratio(ratio, work_type)
    volume_cft = length_ft * width_ft * (thickness_inch / 12.0) * count
    wet_m3 = volume_cft * CFT_TO_M3

    if work_type in CONCRETE:
        if len(r) != 3:
            r = DEFAULT_RATIOS[work_type]
        dry = wet_m3 * 1.54
        total = sum(r)
        cement_m3 = dry * r[0] / total
        sand_cft = dry * r[1] / total / CFT_TO_M3
        agg_cft = dry * r[2] / total / CFT_TO_M3
        extra = {"sand_cft": round(sand_cft), "stone_or_brick_chips_cft": round(agg_cft)}
    elif work_type == "plaster":
        r = r[:2] if len(r) >= 2 else DEFAULT_RATIOS["plaster"]
        dry = wet_m3 * 1.27
        cement_m3 = dry * r[0] / (r[0] + r[1])
        extra = {"sand_cft": round(dry * r[1] / (r[0] + r[1]) / CFT_TO_M3)}
    else:  # brick_work
        r = r[:2] if len(r) >= 2 else DEFAULT_RATIOS["brick_work"]
        dry = wet_m3 * 0.30 * 1.33
        cement_m3 = dry * r[0] / (r[0] + r[1])
        extra = {"sand_cft": round(dry * r[1] / (r[0] + r[1]) / CFT_TO_M3), "bricks_approx": round(volume_cft * 12)}

    bags = cement_m3 / BAG_M3
    return {
        "work_type": work_type,
        "ratio": ":".join(f"{x:g}" for x in r),
        "volume_cft": round(volume_cft, 1),
        "cement_bags": math.ceil(bags),
        "cement_bags_with_5pct_wastage": math.ceil(bags * 1.05),
        **extra,
        "note": "Approximate estimate using standard thumb rules. The site engineer should confirm quantities.",
    }
