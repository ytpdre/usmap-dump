#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UE5EA 人物模型贴图重绑（CI 版）。

依据 tex_audit 的客观审计结果，仅做有语义依据的低风险修复：
  1) 语义错配重绑：把与目标部件不同套的贴图替换为同模型内语义匹配的贴图
     （如 MIKAN 裙褶/蕾丝误用白鞋图 → 改用 dress 裙图；HARUNA 裙内衬改用 skirt 图）
  2) 不做 UV 重映射：眼睛/睫毛 UV 位于负坐标区属 UE EB 平面 + REPEAT 语义，越界不代表错误
  3) 不做配色改动：现有 flat 色值与同模型贴图平均色一致（HARUNA 绿系、TIA 金发、YAMI 炭黑、MOMO 粉发）

用法：python tex_rebind.py --src <基线 glb 目录> --out <输出目录>
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meshops as M

# 模型 -> {材质名: 语义标签}；语义标签用于在同模型内定位源贴图
REBIND = {
    "MIKAN": {
        "Slot05_dress_frill": "dress",
        "Slot06_dress_frill2": "dress",
        "Slot09_skirt_frill": "dress",
        "Slot10_skirt_frill2": "dress",
        "Slot11_frill3": "dress",
    },
    "HARUNA": {
        "Slot13_skirt_in": "skirt",
    },
}
# 语义标签 -> 同模型内提供该语义贴图的材质名
SEMANTIC = {
    "MIKAN": {"dress": "Slot04_dress"},
    "HARUNA": {"skirt": "Slot12_skirt"},
}
SKIP = {"LAPIN"}


def mat_name(j, i):
    return j["materials"][i].get("name", "")


def tex_source(j, mi):
    pbr = j["materials"][mi].get("pbrMetallicRoughness", {})
    t = pbr.get("baseColorTexture", {}).get("index")
    if t is None:
        return None
    return j["textures"][t].get("source")


def rebind(j, name_mat, name_donor):
    idx = {mat_name(j, i): i for i in range(len(j["materials"]))}
    if name_mat not in idx or name_donor not in idx:
        return None
    mi, di = idx[name_mat], idx[name_donor]
    dtex = j["materials"][di]["pbrMetallicRoughness"].get("baseColorTexture", {}).get("index")
    if dtex is None:
        return None
    before = tex_source(j, mi)
    j["materials"][mi]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": dtex}
    # 保持白色基色乘数，避免二次染色
    j["materials"][mi]["pbrMetallicRoughness"]["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
    after = tex_source(j, mi)
    return before, after


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    report = {}
    for f in sorted(os.listdir(a.src)):
        if not f.lower().endswith(".glb"):
            continue
        model = os.path.splitext(f)[0]
        if model in SKIP:
            continue
        path = os.path.join(a.src, f)
        if model not in REBIND:
            # 无修复项：原样复制，保证字节不变
            with open(path, "rb") as r, open(os.path.join(a.out, f), "wb") as w:
                w.write(r.read())
            report[model] = {"changed": [], "unchanged_copy": True}
            continue
        j, bin_ = M.load(path)
        changes = []
        for mname, tag in REBIND[model].items():
            donor = SEMANTIC.get(model, {}).get(tag)
            r = rebind(j, mname, donor) if donor else None
            if r and r[0] != r[1]:
                changes.append({"material": mname, "from_img": r[0], "to_img": r[1], "donor": donor})
        M.save(os.path.join(a.out, f), j, bin_)
        report[model] = {"changed": changes}
        print(f"[rebind] {model} 改动 {len(changes)} 项", flush=True)
        for c in changes:
            print("   ", c["material"], "img", c["from_img"], "->", c["to_img"], "(donor", c["donor"], ")", flush=True)
    with open(os.path.join(a.out, "rebind-report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    total = sum(len(v.get("changed", [])) for v in report.values())
    print("[rebind] total", total)


if __name__ == "__main__":
    main()