"""材质名 -> 贴图 / 颜色 解析表（Emilia's PLAYROOM ActorX 资产）。

依据：全量 129 个 PSK/PSKX 里只有 98 个唯一材质名，角色贴图总数也很少
（TIA 18 张、EMI 17、mikan 6、LITO 3），因此用显式规则表比启发式模糊匹配可靠。
未匹配的材质回退纯色 PBR，避免绑错贴图导致视觉破坏。

resolve(material) -> dict(name, tex, how, color, alpha)
"""

import re

# ---- 显式绑定规则：(正则, 贴图 basename, 标签) 按顺序首个命中 ----
RULES = [
    (r'^lito-face', 'LITO-KAO', 'face'),
    (r'^lito-body', 'LITO-BODYtex', 'body'),
    (r'^tia-kao', 'tex_kao_TIA', 'face'),
    (r'^tia-kami2', 'tex_kami0_TIA', 'hair'),
    (r'^tia-kami0$', 'tex_kami', 'hair'),
    (r'^(kami-wet|tia-hair)', 'tex_kami0_TIA', 'hair'),
    (r'^(tia-body|tia-__body|tia-kyouei|body$)', 'tex_body_tiayu-003', 'body'),
    (r'^tia-eyes_l', 'tex_eyes_TIA_l', 'eye'),
    (r'^tia-eyes_r', 'tex_eyes_TIA_r', 'eye'),
    (r'^tia-eyes_star', 'tex_eyes_TIA_l', 'eye'),
    (r'^tia-eye_base', 'tex_eyesbase_TIA', 'eye'),
    (r'^tia-pants\d', 'tex_pants2_TIA', 'cloth'),
    (r'^(tia-tights|tiatights|tia-g_tights)', 'tex_g_tights_lace_TIA3', 'cloth'),
    (r'^tia-garterbelt', 'tex_garterbelt_TIA3', 'cloth'),
    (r'^emi-katu$', 'EMI-torsowood_Base_color', 'body'),
]

COLOR_RULES = [
    (r'bunny-pon|^top-wh|-wh$', (0.93, 0.93, 0.95)),
    (r'bunny-black|black|-bk$', (0.06, 0.06, 0.07)),
    (r'tiara-red', (0.62, 0.07, 0.09)),
    (r'bikini|mizugi|swim', (0.85, 0.62, 0.68)),
    (r'stock|kutu|butu|shoes|boots', (0.10, 0.10, 0.12)),
    (r'skirt|pants|shirts|top', (0.80, 0.80, 0.84)),
    (r'skin|body|hada', (0.87, 0.70, 0.60)),
    (r'kami|hair', (0.33, 0.21, 0.15)),
    (r'matuge|lash|haguki|grove', (0.25, 0.16, 0.14)),
    (r'gold|tiara', (0.83, 0.68, 0.28)),
    (r'sita', (0.90, 0.90, 0.92)),
    (r'octa|icosa|arena|cup|coffee|moza|default|^mat\d|^rb$|^trans$', (0.72, 0.72, 0.75)),
]

DEFAULT_COLOR = (0.72, 0.72, 0.76)


def _color(name):
    n = name.lower()
    for pat, c in COLOR_RULES:
        if re.search(pat, n):
            return c
    return DEFAULT_COLOR


def resolve(material):
    n = (material or '').strip()
    low = n.lower()
    tex = None
    how = 'color'
    for pat, texname, _tag in RULES:
        if re.search(pat, low):
            tex = texname
            how = 'rule'
            break
    alpha = 'MASK' if (tex and re.search(r'kami|hair|matuge|lash', low)) else 'OPAQUE'
    return {'name': n, 'tex': tex, 'how': how, 'color': _color(n), 'alpha': alpha}


def table():
    return [{'pattern': p, 'texture': t, 'tag': g} for p, t, g in RULES]
