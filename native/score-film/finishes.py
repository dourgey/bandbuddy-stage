"""Lacquer palettes for existing stage meshes. All colour stops are authored in sRGB."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


@dataclass(frozen=True)
class Paint:
    name: str
    color: str
    shoulder: str = ""
    edge: str = ""
    metallic: float = 0.0
    roughness: float = 0.24
    grain: float = 1.0


# The stock finish always bypasses the shader's paint branch. Its colour is
# a UI swatch only. Other finishes use the paint colour at the centre of a
# burst and preserve the original shadows, wear masks and wood figuring.
_FENDER = {
    "sunburst": Paint("三色渐变", "#f5ad47", "#b43319", "#231518"),
    "lake_placid": Paint("湖蓝金属", "#4084bb", metallic=0.39),
    "olympic": Paint("奥林匹克白", "#fff6db"),
    "candy_apple": Paint("糖果苹果红", "#c21b2b", metallic=0.32),
    "fiesta": Paint("嘉年华红", "#fc6556"),
    "black": Paint("亮黑", "#18181c", roughness=0.19),
    "surf": Paint("海沫绿", "#8fdfc2"),
}

_PAINTS = {
    "synth": {
        "original": Paint("原色 · SE 渐变红", "#c32c2c"),
        "graphite": Paint("石墨黑", "#30333b", metallic=0.24, roughness=0.35),
        "titanium": Paint("钛银", "#8d9198", metallic=0.42),
        "night": Paint("深海蓝", "#305083", metallic=0.28),
        "forest": Paint("松石绿", "#20655f", metallic=0.21),
        "wine": Paint("勃艮第红", "#822738", metallic=0.2),
    },
    "lp": {
        "original": Paint("原色 · 金顶", "#ce9743"),
        "cherry": Paint("经典樱桃渐变", "#ffb74c", "#d83914", "#811010"),
        "tobacco": Paint("烟草渐变", "#ec9b37", "#7f3215", "#24161a"),
        "bourbon": Paint("波本渐变", "#ffa144", "#ad3b16", "#56201b"),
        "ebony": Paint("乌木黑", "#181719", roughness=0.19),
        "wine": Paint("酒红", "#94152f", "#79132a", "#4a0b1d"),
        "ocean": Paint("海蓝渐变", "#34afe4", "#194999", "#12234b"),
    },
    "tele": {"original": Paint("原色 · 奶糖金", "#dfa54e"), **_FENDER},
    "bass": {"original": Paint("原色 · 桦木绿", "#c5c689"), **_FENDER},
    "prs": {
        "original": Paint("原色 · 深樱桃渐变", "#c43d10", "#89180a", "#2f0805"),
        "whale": Paint("褪色鲸蓝", "#a2d6e5", "#467fa1", "#122439"),
        "charcoal": Paint("炭灰渐变", "#c4bdb2", "#595452", "#141316"),
        "purple_mist": Paint("紫雾", "#ceb2e1", "#773992", "#29153c"),
        "tiger": Paint("金虎", "#ffe669", "#e58010", "#97390d"),
        "cobalt": Paint("钴蓝烟熏", "#42ceff", "#164eaf", "#090c25"),
        "black_gold": Paint("黑金渐变", "#f0b756", "#733716", "#130e0e"),
    },
    "jem": {
        "original": Paint("原色 · 珍珠白", "#edf1f4"),
        "desert": Paint("沙漠黄", "#fff527"),
        "loch_ness": Paint("尼斯湖绿", "#69fa42"),
        "shock": Paint("荧光粉", "#ff2892"),
        "black": Paint("亮黑", "#1c1c22", roughness=0.19),
        "blue": Paint("电光蓝", "#1155cc", metallic=0.24),
    },
    "tama": {
        "original": Paint("原色 · 海蓝波纹", "#245188"),
        "molten": Paint("熔棕渐变", "#ed8644", "#a9451c", "#4c1513"),
        "piano": Paint("钢琴黑", "#1e1c23", roughness=0.15, grain=0.15),
        "amethyst": Paint("雾紫渐变", "#cd9ae3", "#843f98", "#431757"),
        "sapphire": Paint("蓝宝石渐变", "#31bbef", "#1055ba", "#161346", metallic=0.22),
        "pearl": Paint("复古珍珠白", "#fff2cd", metallic=0.15, grain=0.48),
        "champagne": Paint("香槟闪", "#e7b880", metallic=0.45, grain=0.44),
        "turquoise": Paint("松石珍珠", "#36dec9", metallic=0.22),
    },
}

_PAINTS["nord"] = {**_PAINTS["synth"], "original": Paint("原色 · 舞台红", "#c51433")}
FINISHES = {model: {k: p.name for k, p in paints.items()} for model, paints in _PAINTS.items()}
SWATCHES = {model: {k: p.color for k, p in paints.items()} for model, paints in _PAINTS.items()}

# These are actual glTF material names, with shared edge meshes treated
# separately from the tops. The integer selects a branch in SURFACE_FS.
PAINTED = {
    "synth": {"SE panel": 9},
    "nord": {"Nord lacquer": 9, "Nord panel": 9},
    "lp": {"Bronze powder nitro": 1},
    "tele": {"Butterscotch ash": 2, "Swamp ash": 3},
    "prs": {"Dark cherry sunburst": 4},
    "jem": {"WH gloss": 5, "Alder edge": 6},
    "bass": {"Birch Green": 7},
    "tama": {"OceanRipple": 8},
}


def swatch_colors(model, key):
    """Centre, shoulder and rim colour stops for a UI sample of the actual stain."""
    p = _PAINTS[model][key]
    return p.color, p.shoulder or p.color, p.edge or p.color


def _linear(hex_color):
    def decode(c):
        x = c / 255
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    return tuple(decode(c) for c in bytes.fromhex(hex_color[1:]))


@lru_cache(maxsize=64)
def paint_values(model, finish):
    if finish == "original" or finish not in _PAINTS[model]:
        return None
    p = _PAINTS[model][finish]
    return (
        *map(_linear, swatch_colors(model, finish)),
        (p.metallic, p.roughness, p.grain, float(bool(p.edge))),
    )


@lru_cache(maxsize=1)
def _grain():
    # The opaque Goldtop and Birch Green assets have no underlying wood
    # image. Add stable, nonperiodic fibres only for transparent finishes.
    rng = np.random.default_rng(1959)

    def layer(w, h):
        noise = Image.fromarray(rng.standard_normal((h, w), dtype="f4"))
        return np.asarray(noise.resize((768, 512), Image.Resampling.BICUBIC))

    fibres = 128 + 23 * layer(5, 54) + 20 * layer(10, 220) + 18 * layer(51, 512)
    return Image.fromarray(np.clip(fibres, 0, 255).astype("u1"))


def burst_mask(positions, indices):
    """Project the actual body outline in millimetres to follow waist and cutaways."""
    mask = Image.new("L", (768, 512))
    draw = ImageDraw.Draw(mask)
    xy = np.rint(positions[:, :2] - (256, -256)).astype(np.int32)
    for triangle in xy[indices.reshape(-1, 3)].reshape(-1, 6).tolist():
        draw.polygon(triangle, fill=255)
    # Two scales soften the band inward while retaining the narrow horns.
    edge = Image.blend(
        mask.filter(ImageFilter.GaussianBlur(11)), mask.filter(ImageFilter.GaussianBlur(34)), 0.65
    )
    return Image.merge("LA", (edge, _grain()))
