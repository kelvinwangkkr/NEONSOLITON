#!/usr/bin/env python3
"""Independent verification of the TTAN Q3 FY2027 post-print scorecard,
Preview v3 Brier and line-by-line hit rules, entry-rule arithmetic, and the
Max billing-lag challenge against Model v0.4 (level and pace workbooks).

Uses Python standard library only (no openpyxl/pandas required).
Reads only company-reported figures and SOLITON's own frozen estimates,
scorecard, and model workbooks. Prints no licensed vendor or broker figures.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any


DEFAULT_PACK_ROOT = Path(
    r"c:\Users\kelvi\OneDrive\Desktop\Soliton Hedge Fund\_gemini_pack_20261205"
)
RUN_REL = Path("3_names/TTAN/runs/postprint_q3fy27_20261204")

NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def load_xlsx_sheets(
    xlsx_path: Path, wanted_sheets: set[str]
) -> dict[str, dict[str, tuple[Any, str | None]]]:
    """Return {sheet_name: {cell_ref: (cached_value, formula_or_None)}}."""
    out: dict[str, dict[str, tuple[Any, str | None]]] = {}
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{NS_MAIN}si"):
                parts = [t.text or "" for t in si.iter(f"{NS_MAIN}t")]
                shared.append("".join(parts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in rels_root.findall(f"{NS_PKG_REL}Relationship")
        }

        sheet_targets: dict[str, str] = {}
        sheets_el = wb_root.find(f"{NS_MAIN}sheets")
        if sheets_el is not None:
            for s in sheets_el.findall(f"{NS_MAIN}sheet"):
                name = s.attrib["name"]
                if name in wanted_sheets:
                    rid = s.attrib[f"{NS_REL}id"]
                    target = rid_to_target[rid].lstrip("/")
                    if not target.startswith("xl/"):
                        target = "xl/" + target
                    sheet_targets[name] = target

        for name, target in sheet_targets.items():
            cells: dict[str, tuple[Any, str | None]] = {}
            s_root = ET.fromstring(zf.read(target))
            for c in s_root.iter(f"{NS_MAIN}c"):
                ref = c.attrib.get("r")
                if not ref:
                    continue
                t = c.attrib.get("t")
                f_el = c.find(f"{NS_MAIN}f")
                v_el = c.find(f"{NS_MAIN}v")
                formula = f_el.text if f_el is not None else None
                val: Any = None
                if v_el is not None and v_el.text is not None:
                    raw = v_el.text
                    if t == "s":
                        val = shared[int(raw)]
                    elif t == "b":
                        val = raw == "1"
                    elif t in ("str", "e"):
                        val = raw
                    else:
                        try:
                            val = float(raw)
                        except ValueError:
                            val = raw
                elif t == "inlineStr":
                    is_el = c.find(f"{NS_MAIN}is")
                    if is_el is not None:
                        val = "".join(x.text or "" for x in is_el.iter(f"{NS_MAIN}t"))
                if val is not None or formula is not None:
                    cells[ref] = (val, formula)
            out[name] = cells
    return out


# ---------------------------------------------------------------------------
# 1. Frozen scorecard recomputation (Catalyst Path v2 P0-P8 + Preview v3 s8)
# ---------------------------------------------------------------------------

def recompute_scorecard(run_dir: Path) -> dict[str, Any]:
    json_path = run_dir / "events/TTAN_print_scorecard_Q3FY27.json"
    csv_path = run_dir / "events/TTAN_print_scorecard_Q3FY27.csv"
    sc_json = json.loads(json_path.read_text(encoding="utf-8"))
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        sc_csv = list(csv.DictReader(fh))

    # Company-reported Q3 FY27 primary figures (release / deck / call, 3 Dec 2026)
    rep = {
        "q3_rev": 295.982,
        "q3_rev_py": 249.163,
        "q3_guide_mid": 286.0,
        "fy27_rev_mid_old": 1141.5,
        "fy27_rev_mid_new": 1153.0,      # $1,152-$1,154mm
        "q3_sub": 219.118,
        "q2_sub": 212.373,
        "q3_sub_py": 182.778,
        "q3_usage": 70.056,
        "q3_gtv_bn": 25.3,
        "q3_gtv_py_bn": 21.7,
        "q3_gtv_adj_yoy_pct": 17.0,      # CFO ex business days & weather
        "max_enrolled_q3": 500.0,        # "~500" as of 31 Oct 2026
        "max_fy27_target_old": 700.0,
        "max_fy27_target_new": 800.0,    # "nearly 800"
        "max_uplift_preserved": True,    # "consistent around this 2x"
        "max_lag_stated_dollars": True,  # "$2mm to $3mm over the rest of FY27"
        "q4_rev_guide_mid": 295.0,       # $294-$296mm
        "nine_m_rev": 857.562,
        "q4_fy26_rev": 253.987,
        "net_ret_gt_110_repeated": True,
        "gross_ret_gt_95_in_primary": False,  # not in release/deck/call; awaits 10-Q
        "gross_ret_phrase_changed": False,
        "q3_ng_opinc": 39.868,
        "q3_ng_opinc_guide_mid": 29.5,
        "fy27_ng_opinc_mid_old": 153.0,  # $152-$154mm
        "fy27_ng_opinc_mid_new": 163.5,  # $163-$164mm
    }

    beat = rep["q3_rev"] - rep["q3_guide_mid"]
    fy_raise = rep["fy27_rev_mid_new"] - rep["fy27_rev_mid_old"]
    usage_bp = (rep["q3_usage"] / (rep["q3_gtv_bn"] * 1000.0)) * 10000.0
    usage_bp_lo = (rep["q3_usage"] / (25.35 * 1000.0)) * 10000.0
    usage_bp_hi = (rep["q3_usage"] / (25.25 * 1000.0)) * 10000.0
    implied_q4 = rep["fy27_rev_mid_new"] - rep["nine_m_rev"]
    q4_guide_yoy = (rep["q4_rev_guide_mid"] / rep["q4_fy26_rev"] - 1.0) * 100.0
    q4_implied_yoy = (implied_q4 / rep["q4_fy26_rev"] - 1.0) * 100.0
    q4_16pct_line = rep["q4_fy26_rev"] * 1.16

    def eval_rows(
        ramp_stretched: bool = False,
        override_p7: bool = False,
        sub_override: float | None = None,
    ) -> list[dict[str, Any]]:
        sub_val = rep["q3_sub"] if sub_override is None else sub_override
        rows = []

        # P1 Revenue (w=1)
        if rep["q3_rev"] >= 294.0 and fy_raise >= beat:
            b, s = "hold", 1.0
        elif beat < 5.0 and fy_raise <= 0.0:
            b, s = "kill", 0.0
        else:
            b, s = "mixed", 0.5
        rows.append({
            "id": "P1", "weight": 1, "band": b, "score": s,
            "metric": f"rev=${rep['q3_rev']:.3f}mm, beat=+${beat:.3f}mm, FY raise=+${fy_raise:.1f}mm",
        })

        # P2 Subscription (w=2)
        if sub_val >= 219.0:
            b, s = "hold", 2.0
        elif sub_val < 217.0 and not rep["max_lag_stated_dollars"]:
            b, s = "kill", 0.0
        else:
            b, s = "mixed", 1.0
        rows.append({
            "id": "P2", "weight": 2, "band": b, "score": s,
            "metric": f"sub=${sub_val:.3f}mm (buffer +${sub_val - 219.0:.3f}mm / +{(sub_val / 219.0 - 1) * 100:.3f}%)",
        })

        # P3 GTV (w=1) — restated kill in Preview v3 s8: adj YoY < 15%
        if rep["q3_gtv_adj_yoy_pct"] < 15.0:
            b, s = "kill", 0.0
        elif rep["q3_gtv_bn"] >= 25.0:
            b, s = "hold", 1.0
        else:
            b, s = "mixed", 0.5
        rows.append({
            "id": "P3", "weight": 1, "band": b, "score": s,
            "metric": f"GTV=${rep['q3_gtv_bn']:.1f}bn (+{(rep['q3_gtv_bn'] / rep['q3_gtv_py_bn'] - 1) * 100:.2f}% rep, {rep['q3_gtv_adj_yoy_pct']:.0f}% adj)",
        })

        # P4 Usage rate (w=1)
        if usage_bp >= 26.5:
            b, s = "hold", 1.0
        elif usage_bp < 26.0:
            b, s = "kill", 0.0
        else:
            b, s = "mixed", 0.5
        rows.append({
            "id": "P4", "weight": 1, "band": b, "score": s,
            "metric": f"usage_rate={usage_bp:.2f}bp (GTV-rounding range {usage_bp_lo:.2f}-{usage_bp_hi:.2f}bp)",
        })

        # P5 Max target & count (w=2)
        if ramp_stretched or (rep["max_fy27_target_new"] < rep["max_fy27_target_old"]) or (not rep["max_uplift_preserved"]):
            b, s = "kill", 0.0
        elif rep["max_fy27_target_new"] >= rep["max_fy27_target_old"] and not ramp_stretched:
            b, s = "hold", 2.0
        else:
            b, s = "mixed", 1.0
        rows.append({
            "id": "P5", "weight": 2, "band": b, "score": s,
            "metric": f"Max~{rep['max_enrolled_q3']:.0f}, FY target 'nearly 800', ramp_stretched={ramp_stretched}",
        })

        # P6 Full-year guide & implied Q4 (w=1)
        if fy_raise <= 0.0:
            b, s = "kill", 0.0
        elif fy_raise >= beat and rep["q4_rev_guide_mid"] >= q4_16pct_line and implied_q4 >= q4_16pct_line:
            b, s = "hold", 1.0
        else:
            b, s = "mixed", 0.5
        rows.append({
            "id": "P6", "weight": 1, "band": b, "score": s,
            "metric": f"Q4 guide mid=${rep['q4_rev_guide_mid']:.1f}mm (+{q4_guide_yoy:.2f}%), implied=${implied_q4:.3f}mm (+{q4_implied_yoy:.2f}%) vs 16% line ${q4_16pct_line:.3f}mm",
        })

        # P7 Retention wording (w=1)
        if rep["gross_ret_phrase_changed"]:
            b, s = "kill", 0.0
        elif rep["net_ret_gt_110_repeated"] and (rep["gross_ret_gt_95_in_primary"] or override_p7):
            b, s = "hold", 1.0
        else:
            b, s = "mixed", 0.5
        rows.append({
            "id": "P7", "weight": 1, "band": b, "score": s,
            "metric": f"net>110%={rep['net_ret_gt_110_repeated']}, gross>95%_in_primary={rep['gross_ret_gt_95_in_primary']}, override={override_p7}",
        })

        # P8 Non-GAAP operating income (w=1)
        if rep["fy27_ng_opinc_mid_new"] < rep["fy27_ng_opinc_mid_old"]:
            b, s = "kill", 0.0
        elif rep["fy27_ng_opinc_mid_new"] >= rep["fy27_ng_opinc_mid_old"]:
            b, s = "hold", 1.0
        else:
            b, s = "mixed", 0.5
        rows.append({
            "id": "P8", "weight": 1, "band": b, "score": s,
            "metric": f"Q3 OpInc=${rep['q3_ng_opinc']:.3f}mm vs ${rep['q3_ng_opinc_guide_mid']:.1f}mm; FY ${rep['fy27_ng_opinc_mid_old']:.1f}->${rep['fy27_ng_opinc_mid_new']:.1f}mm",
        })
        return rows

    def summarize_p0(rows: list[dict[str, Any]]) -> dict[str, Any]:
        total = sum(r["score"] for r in rows)
        kills = sum(1 for r in rows if r["band"] == "kill")
        p2_hold = next(r for r in rows if r["id"] == "P2")["band"] == "hold"
        if kills > 0 or total < 6.0:
            cls = "Less bullish"
        elif p2_hold and total >= 8.0:
            cls = "More bullish"
        else:
            cls = "Mixed"
        return {"total": total, "kills": kills, "p2_hold": p2_hold, "class": cls}

    strict_rows = eval_rows(ramp_stretched=False, override_p7=False)
    override_rows = eval_rows(ramp_stretched=False, override_p7=True)
    sub_cliff_strict = eval_rows(ramp_stretched=False, override_p7=False, sub_override=218.9)
    sub_cliff_override = eval_rows(ramp_stretched=False, override_p7=True, sub_override=218.9)
    callback_kill_rows = eval_rows(ramp_stretched=True, override_p7=False)

    json_scores = {
        r["line"].split()[0]: float(r["score"])
        for r in sc_json["rows"]
        if not r["line"].startswith("P0")
    }
    csv_scores = {
        r["line"].split()[0]: float(r["score"])
        for r in sc_csv
        if not r["line"].startswith("P0")
    }
    diffs = []
    for r in strict_rows:
        rid = r["id"]
        if abs(r["score"] - json_scores[rid]) > 1e-9 or abs(r["score"] - csv_scores[rid]) > 1e-9:
            diffs.append({
                "row": rid,
                "strict_score": r["score"],
                "strict_band": r["band"],
                "json_score": json_scores[rid],
                "csv_score": csv_scores[rid],
            })

    return {
        "strict_rows": strict_rows,
        "strict_p0": summarize_p0(strict_rows),
        "override_p0": summarize_p0(override_rows),
        "sub_cliff_strict_p0": summarize_p0(sub_cliff_strict),
        "sub_cliff_override_p0": summarize_p0(sub_cliff_override),
        "callback_kill_p0": summarize_p0(callback_kill_rows),
        "json_recorded_total": sc_json["score_total"],
        "json_written_stamp": sc_json["written"],
        "diffs_vs_committed": diffs,
    }


# ---------------------------------------------------------------------------
# 2. Preview v3 Section 12 Brier scores & Section 4 line-by-line hit rules
# ---------------------------------------------------------------------------

def check_preview_scoring(
    run_dir: Path, level_mod: dict[str, tuple[Any, str | None]]
) -> dict[str, Any]:
    p1a_text = (run_dir / "research/TTAN_postprint_pass1A_Q3FY27.md").read_text(encoding="utf-8")
    freeze = json.loads(
        (run_dir / "_brief/frozen/TTAN_estimates_freeze_Q3FY27_20261202.json").read_text(
            encoding="utf-8"
        )
    )
    hr = freeze["hit_rules"]
    q4_hr = freeze["guidance_call"]["first_q4_guide_midpoint"]

    def mod_num(ref: str) -> float:
        v = level_mod.get(ref, (0.0, None))[0]
        return float(v) if isinstance(v, (int, float)) else 0.0

    # Parse Step 4 Brier table from Pass 1A and recompute exact squared errors
    in_step4 = False
    brier_rows: list[dict[str, Any]] = []
    for line in p1a_text.splitlines():
        if line.startswith("## Step 4."):
            in_step4 = True
            continue
        if in_step4 and line.startswith("## "):
            break
        if in_step4 and line.startswith("|") and not line.startswith("|---"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if cols and cols[0].isdigit() and len(cols) >= 5:
                p_val = float(cols[2].replace("%", "")) / 100.0
                out_str = cols[3].lower()
                if out_str.startswith("yes"):
                    y_val: int | None = 1
                    calc = (1.0 - p_val) ** 2
                elif out_str.startswith("no"):
                    y_val = 0
                    calc = (0.0 - p_val) ** 2
                else:
                    # Pending 50% coin flip -> 0.25 under either outcome
                    y_val = None
                    calc = (1.0 - p_val) ** 2
                rep_b = float(cols[4].split()[0])
                brier_rows.append({
                    "num": int(cols[0]),
                    "item": cols[1],
                    "p": p_val,
                    "y": y_val,
                    "reported_brier": rep_b,
                    "calc_brier": calc,
                    "abs_diff": abs(rep_b - calc),
                })

    brier_sum = sum(r["calc_brier"] for r in brier_rows)
    brier_mean = brier_sum / len(brier_rows) if brier_rows else 0.0
    # If Brier #9 ("Max target kept or raised, ramp unchanged", p=0.70) flips to No under callback
    brier_sum_if_ramp_stretched = brier_sum - (1.0 - 0.70) ** 2 + (0.0 - 0.70) ** 2

    # Preview v3 Section 4 line-by-line hit rules loaded directly from frozen JSON
    # Actuals verified from company-reported Q3 primary intake & Model v0.4 MOD col S
    ng_gm_pct = mod_num("S44") * 100.0  # 220.079 / 295.982 = 74.356% (release p9: 74.4%)
    ng_eps = mod_num("S72")             # 0.3537 diluted non-GAAP EPS
    s4_checks = [
        ("Total revenue ($mm)", 295.982, float(hr["rev"]["low"]), float(hr["rev"]["high"])),
        ("Platform revenue ($mm)", 289.174, float(hr["plat"]["low"]), float(hr["plat"]["high"])),
        ("Subscription revenue ($mm)", 219.118, float(hr["subs"]["low"]), float(hr["subs"]["high"])),
        ("Usage revenue ($mm)", 70.056, float(hr["usage"]["low"]), float(hr["usage"]["high"])),
        ("Professional services ($mm)", 6.808, float(hr["ps"]["low"]), float(hr["ps"]["high"])),
        ("GTV ($bn)", 25.3, float(hr["gtv"]["low"]), float(hr["gtv"]["high"])),
        ("Usage rate (bp)", 70.056 / 25.3 * 10.0, float(hr["rate"]["low"]), float(hr["rate"]["high"])),
        ("Non-GAAP gross margin (%)", ng_gm_pct, float(hr["gp_pct"]["low"]), float(hr["gp_pct"]["high"])),
        ("Non-GAAP operating income ($mm)", 39.868, float(hr["oi"]["low"]), float(hr["oi"]["high"])),
        ("Non-GAAP diluted EPS ($)", ng_eps, float(hr["eps"]["low"]), float(hr["eps"]["high"])),
        ("Max enrolled locations", 500.0, float(hr["max_locations"]["low"]), float(hr["max_locations"]["high"])),
        ("Q4 FY27 revenue guide mid ($mm)", 295.0, float(q4_hr["low"]), float(q4_hr["high"])),
    ]
    s4_results = []
    for name, actual, lo, hi in s4_checks:
        hit = lo - 1e-9 <= actual <= hi + 1e-9
        status = "HIT" if hit else ("MISS_HIGH" if actual > hi else "MISS_LOW")
        s4_results.append({"line": name, "actual": actual, "lo": lo, "hi": hi, "status": status})

    return {
        "brier_rows": brier_rows,
        "brier_sum": brier_sum,
        "brier_mean": brier_mean,
        "brier_sum_if_ramp_stretched": brier_sum_if_ramp_stretched,
        "brier_mean_if_ramp_stretched": brier_sum_if_ramp_stretched / len(brier_rows),
        "s4_results": s4_results,
        "s4_hits": sum(1 for r in s4_results if r["status"] == "HIT"),
        "s4_total": len(s4_results),
    }


# ---------------------------------------------------------------------------
# 3. Entry rule arithmetic & payoff asymmetry check
# ---------------------------------------------------------------------------

def check_entry_rule(level_val: dict[str, Any], pace_val: dict[str, Any]) -> dict[str, Any]:
    d_trade = dt.date(2026, 12, 4)
    d_target = dt.date(2028, 1, 31)
    days = (d_target - d_trade).days  # 423
    t_exact = days / 365.0
    t_run = 1.158

    base_level = level_val["val_t_base"]
    base_pace = pace_val["val_t_base"]
    bear_level = level_val["val_t_bear"]
    bull_level = level_val["val_t_bull"]
    risk_case = level_val["val_t_risk"]

    entry_level_run = base_level / (1.15 ** t_run)
    entry_level_exact = base_level / (1.15 ** t_exact)
    entry_pace_run = base_pace / (1.15 ** t_run)
    entry_pace_exact = base_pace / (1.15 ** t_exact)

    buy_px = round(entry_level_run, 2)
    up_base = base_level / buy_px - 1.0
    up_bull = bull_level / buy_px - 1.0
    dn_bear = bear_level / buy_px - 1.0
    dn_risk = risk_case / buy_px - 1.0

    ev_20_50_30 = 0.20 * bear_level + 0.50 * base_level + 0.30 * bull_level
    ev_30_50_20 = 0.30 * bear_level + 0.50 * base_level + 0.20 * bull_level

    return {
        "days_to_target": days,
        "t_exact": t_exact,
        "t_run": t_run,
        "entry_level_run": entry_level_run,
        "entry_level_exact": entry_level_exact,
        "entry_pace_run": entry_pace_run,
        "entry_pace_exact": entry_pace_exact,
        "at_max_entry": {
            "buy_px": buy_px,
            "to_base_pct": up_base * 100.0,
            "to_bull_pct": up_bull * 100.0,
            "to_bear_pct": dn_bear * 100.0,
            "to_risk_pct": dn_risk * 100.0,
            "base_over_bear_ratio": up_base / abs(dn_bear),
            "base_over_risk_ratio": up_base / abs(dn_risk),
            "ev_20_50_30": ev_20_50_30,
            "ev_30_50_20": ev_30_50_20,
            "ev_20_50_30_upside_pct": (ev_20_50_30 / buy_px - 1.0) * 100.0,
        },
    }


# ---------------------------------------------------------------------------
# 4. Max billing lag audit against Model v0.4 (level & pace workbooks)
# ---------------------------------------------------------------------------

QUARTER_COLS = [
    ("O", "Q4 FY26A"),
    ("Q", "Q1 FY27A"),
    ("R", "Q2 FY27A"),
    ("S", "Q3 FY27A"),
    ("T", "Q4 FY27E"),
    ("V", "Q1 FY28E"),
    ("W", "Q2 FY28E"),
    ("X", "Q3 FY28E"),
    ("Y", "Q4 FY28E"),
    ("AA", "Q1 FY29E"),
    ("AB", "Q2 FY29E"),
    ("AC", "Q3 FY29E"),
    ("AD", "Q4 FY29E"),
]


def audit_model_v04(xlsx_path: Path) -> dict[str, Any]:
    sheets = load_xlsx_sheets(xlsx_path, {"DRIVERS", "MOD", "Valuation"})
    drv = sheets["DRIVERS"]
    mod = sheets["MOD"]
    val = sheets["Valuation"]

    def num(sheet: dict[str, tuple[Any, str | None]], ref: str) -> float:
        v = sheet.get(ref, (0.0, None))[0]
        return float(v) if isinstance(v, (int, float)) else 0.0

    ramp_v04 = [num(drv, f"C{r}") for r in range(155, 160)]
    uplift_k = num(val, "C30")  # Base Max uplift per location ($k/yr) = 70.2
    adds = [num(drv, f"{col}164") for col, _ in QUARTER_COLS]
    mod_max = [num(mod, f"{col}18") for col, _ in QUARTER_COLS]

    def calc_max_series(weights: list[float]) -> list[float]:
        q_uplift_mm = uplift_k / 4000.0
        out = []
        for t in range(len(adds)):
            rev = 0.0
            for k in range(t + 1):
                age = t - k
                w = weights[age] if age < len(weights) else weights[-1]
                rev += adds[k] * w * q_uplift_mm
            out.append(rev)
        return out

    v04_calc = calc_max_series(ramp_v04)
    repro_err = max(abs(a - b) for a, b in zip(v04_calc, mod_max))

    # Index positions in QUARTER_COLS:
    # 0=Q4 FY26A, 1=Q1 FY27A, 2=Q2 FY27A, 3=Q3 FY27A, 4=Q4 FY27E,
    # 5..8 = FY28E, 9..12 = FY29E
    q2_sub = num(mod, "R19")
    q3_sub = num(mod, "S19")
    q2_max = mod_max[2]
    q3_max = mod_max[3]
    v04_h2_fy27 = v04_calc[3] + v04_calc[4]
    v04_fy28 = sum(v04_calc[5:9])
    v04_fy29 = sum(v04_calc[9:13])

    val_spot_price = num(val, "B7")
    val_cash_label = str(val.get("A10", ("", None))[0])
    val_cash_amt = num(val, "B10")
    val_t_bear = num(val, "B43")
    val_t_base = num(val, "C43")
    val_t_bull = num(val, "D43")
    val_t_risk = num(val, "E43")
    val_weights = [num(val, "B45"), num(val, "C45"), num(val, "D45")]
    val_prob_wt = num(val, "B47")
    mult_base = num(val, "C39")
    exit_shares = num(val, "C42")
    fcf_ex_sbc_fy27 = num(val, "B22")
    dpx_per_mm_rev = mult_base / exit_shares

    scenarios = [
        ("v0.4 baseline [0, 0.20, 0.40, 0.70, 1.00]", ramp_v04),
        ("Callback if full at m9 straddled [0, 0.225, 0.45, 0.725, 1.00]", [0.0, 0.225, 0.45, 0.725, 1.0]),
        ("Callback literal 40% [0, 0, 0.40, 0.40, 1.00]", [0.0, 0.0, 0.40, 0.40, 1.0]),
        ("Callback literal 45% [0, 0, 0.45, 0.45, 1.00]", [0.0, 0.0, 0.45, 0.45, 1.0]),
        ("Callback literal 50% [0, 0, 0.50, 0.50, 1.00]", [0.0, 0.0, 0.50, 0.50, 1.0]),
        ("Callback straddled 12m [0, 0.225, 0.45, 0.45, 0.725, 1.00]", [0.0, 0.225, 0.45, 0.45, 0.725, 1.0]),
        ("Callback Q+1=0 straddled 12m [0, 0, 0.225, 0.45, 0.725, 1.00]", [0.0, 0.0, 0.225, 0.45, 0.725, 1.0]),
        ("Immediate billing (no lag: 50% Q0, 100% Q+1+)", [0.5, 1.0, 1.0, 1.0, 1.0]),
    ]

    scen_rows = []
    for name, w in scenarios:
        s = calc_max_series(w)
        h2_27 = s[3] + s[4]
        fy28 = sum(s[5:9])
        fy29 = sum(s[9:13])
        d_fy28 = fy28 - v04_fy28
        d_fy29_pure = fy29 - v04_fy29
        # MOD R19 formula (T19 = S19 + T17 + (T18 - S18)) anchors forecast Sub to actual Q3 Sub (S19).
        # Changing Q3 Max (S18) shifts every subsequent forecast quarter's Sub by +(q3_max - s[3]).
        d_fy29_anchored = d_fy29_pure + 4.0 * (q3_max - s[3])
        val_pure = val_t_base + d_fy29_pure * dpx_per_mm_rev
        val_anchored = val_t_base + d_fy29_anchored * dpx_per_mm_rev
        entry_pure = val_pure / (1.15 ** 1.158)
        entry_anchored = val_anchored / (1.15 ** 1.158)
        implied_q3_base_add = (q3_sub - q2_sub) - (s[3] - s[2])
        scen_rows.append({
            "scenario": name,
            "q3_max": s[3],
            "q3_max_qoq": s[3] - s[2],
            "implied_q3_base_add": implied_q3_base_add,
            "h2_fy27_max": h2_27,
            "fy28_max": fy28,
            "d_fy28": d_fy28,
            "fy29_max": fy29,
            "d_fy29_pure": d_fy29_pure,
            "d_fy29_anchored": d_fy29_anchored,
            "val_t_pure": val_pure,
            "val_t_anchored": val_anchored,
            "entry_pure": entry_pure,
            "entry_anchored": entry_anchored,
        })

    return {
        "workbook": xlsx_path.name,
        "ramp_v04": ramp_v04,
        "uplift_k": uplift_k,
        "quarterly_adds": {lbl: a for (_, lbl), a in zip(QUARTER_COLS, adds)},
        "max_repro_err_mm": repro_err,
        "q2_sub": q2_sub,
        "q3_sub": q3_sub,
        "q3_sub_qoq": q3_sub - q2_sub,
        "q2_max": q2_max,
        "q3_max": q3_max,
        "q3_max_qoq": q3_max - q2_max,
        "v04_implied_q3_base_add": (q3_sub - q2_sub) - (q3_max - q2_max),
        "v04_h2_fy27_max": v04_h2_fy27,
        "v04_fy28_max": v04_fy28,
        "v04_fy29_max": v04_fy29,
        "val_spot_price": val_spot_price,
        "val_cash_label": val_cash_label,
        "val_cash_amt": val_cash_amt,
        "val_t_bear": val_t_bear,
        "val_t_base": val_t_base,
        "val_t_bull": val_t_bull,
        "val_t_risk": val_t_risk,
        "val_weights": val_weights,
        "val_prob_wt": val_prob_wt,
        "mult_base": mult_base,
        "exit_shares": exit_shares,
        "fcf_ex_sbc_fy27": fcf_ex_sbc_fy27,
        "dpx_per_mm_rev": dpx_per_mm_rev,
        "mod_r19_q4_formula": mod.get("T19", (None, None))[1],
        "scenarios": scen_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify TTAN Q3 FY27 scorecard, Preview v3 scoring, entry rule, and Max lag model."
    )
    parser.add_argument("--pack-root", type=Path, default=DEFAULT_PACK_ROOT)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    run_dir = args.pack_root / RUN_REL
    if not run_dir.exists():
        print(f"ERROR: run directory not found: {run_dir}", file=sys.stderr)
        return 1

    sc = recompute_scorecard(run_dir)
    level_path = run_dir / "models/TTAN_model_v0_4_level_20261204.xlsx"
    pace_path = run_dir / "models/TTAN_model_v0_4_pace_20261204.xlsx"
    level_mod = load_xlsx_sheets(level_path, {"MOD"})["MOD"]
    prev = check_preview_scoring(run_dir, level_mod)
    level_audit = audit_model_v04(level_path)
    pace_audit = audit_model_v04(pace_path)
    entry = check_entry_rule(level_audit, pace_audit)

    print("=" * 82)
    print("1. TTAN Q3 FY27 SCORECARD RECOMPUTATION (Frozen Catalyst Path v2 + Preview v3 s8)")
    print("=" * 82)
    for r in sc["strict_rows"]:
        print(f"  {r['id']} (w={r['weight']}): {r['band']:5s}  score={r['score']:3.1f}  | {r['metric']}")
    print(f"  Strict P0 total       : {sc['strict_p0']['total']:.1f}/10 | kills={sc['strict_p0']['kills']} | class={sc['strict_p0']['class']}")
    print(f"  Committed JSON P0     : {sc['json_recorded_total']:.1f}/10 (stamp: {sc['json_written_stamp']})")
    print(f"  P2=$218.9mm cliff     : strict={sc['sub_cliff_strict_p0']['total']:.1f}/10 ({sc['sub_cliff_strict_p0']['class']}) vs override={sc['sub_cliff_override_p0']['total']:.1f}/10 ({sc['sub_cliff_override_p0']['class']})")
    print(f"  Callback-kill P0      : {sc['callback_kill_p0']['total']:.1f}/10 | kills={sc['callback_kill_p0']['kills']} | class={sc['callback_kill_p0']['class']} (if P5 'ramp stretched' kill triggered)")
    print("  Row differences vs committed JSON/CSV:")
    for d in sc["diffs_vs_committed"]:
        print(f"    -> {d['row']}: strict={d['strict_score']:.1f} ({d['strict_band']}) vs committed JSON={d['json_score']:.1f}, CSV={d['csv_score']:.1f}")

    print("\n" + "=" * 82)
    print("2. PREVIEW v3 SECTION 12 BRIER & SECTION 4 HIT RULES")
    print("=" * 82)
    max_bdiff = max(r["abs_diff"] for r in prev["brier_rows"])
    print(f"  Section 12 Brier ({len(prev['brier_rows'])} items): sum={prev['brier_sum']:.5f}, mean={prev['brier_mean']:.5f} (max diff vs Pass 1A table={max_bdiff:.4f})")
    print(f"  If Brier #9 ('ramp unchanged') flips to No under callback: sum={prev['brier_sum_if_ramp_stretched']:.5f}, mean={prev['brier_mean_if_ramp_stretched']:.5f}")
    print(f"  Section 4 line-by-line hit rules (deferred by run to Pass 3): {prev['s4_hits']}/{prev['s4_total']} HIT")
    for r in prev["s4_results"]:
        print(f"    {r['status']:9s} | {r['line']:34s} | actual={r['actual']:7.3f} | band=[{r['lo']:.2f}, {r['hi']:.2f}]")

    print("\n" + "=" * 82)
    print("3. ENTRY RULE ARITHMETIC & PAYOFF ASYMMETRY (4 Dec 2026 -> 31 Jan 2028)")
    print("=" * 82)
    print(f"  Days={entry['days_to_target']} | exact T={entry['t_exact']:.6f} yr | run T={entry['t_run']:.3f} yr")
    print(f"  Level (${level_audit['val_t_base']:.2f}): entry(1.158)=${entry['entry_level_run']:.3f} vs exact(423/365)=${entry['entry_level_exact']:.3f}")
    print(f"  Pace  (${pace_audit['val_t_base']:.2f}): entry(1.158)=${entry['entry_pace_run']:.3f} vs exact(423/365)=${entry['entry_pace_exact']:.3f}")
    a = entry["at_max_entry"]
    print(f"  At max entry ${a['buy_px']:.2f}: Base +{a['to_base_pct']:.1f}%, Bull +{a['to_bull_pct']:.1f}%, Bear {a['to_bear_pct']:.1f}%, Risk {a['to_risk_pct']:.1f}%")
    print(f"  Asymmetry ratios: Base/|Bear|={a['base_over_bear_ratio']:.2f}x, Base/|Risk|={a['base_over_risk_ratio']:.2f}x")
    print(f"  Prob-weighted EV: 20/50/30=${a['ev_20_50_30']:.2f} (+{a['ev_20_50_30_upside_pct']:.1f}%) vs stale Valuation tab 30/50/20=${a['ev_30_50_20']:.2f}")

    for audit in (level_audit, pace_audit):
        print("\n" + "=" * 82)
        print(f"4. MAX BILLING LAG AUDIT — {audit['workbook']}")
        print("=" * 82)
        print(f"  DRIVERS ramp weights (Q0..Q4+): {audit['ramp_v04']} | uplift=${audit['uplift_k']:.2f}k/yr | cohort repro err=${audit['max_repro_err_mm']:.9f}mm")
        print(f"  MOD R19 Q4 FY27 formula: {audit['mod_r19_q4_formula']}")
        print(f"  Valuation tab checks: spot_cell=${audit['val_spot_price']:.2f} (13 Nov) | cash_cell='{audit['val_cash_label']}' (${audit['val_cash_amt']:.3f}mm) | weights={audit['val_weights']} -> ${audit['val_prob_wt']:.2f}")
        print(f"  Valuation outputs: Bear=${audit['val_t_bear']:.2f}, Base=${audit['val_t_base']:.2f}, Bull=${audit['val_t_bull']:.2f}, Risk=${audit['val_t_risk']:.2f} | FY27 FCF ex-SBC=${audit['fcf_ex_sbc_fy27']:.2f}mm")
        print(f"  Exit multiple={audit['mult_base']:.1f}x | exit shares={audit['exit_shares']:.3f}mm | dPx/dFY29Rev=${audit['dpx_per_mm_rev']:.4f}/sh per $1mm")
        print(f"  Q3 FY27 Sub QoQ: +${audit['q3_sub_qoq']:.3f}mm (${audit['q2_sub']:.3f}->${audit['q3_sub']:.3f}mm)")
        print(f"  v0.4 Q3 Max QoQ: +${audit['q3_max_qoq']:.3f}mm (${audit['q2_max']:.3f}->${audit['q3_max']:.3f}mm)")
        print(f"  ==> v0.4 implied Q3 base sub add (ex-Max): +${audit['v04_implied_q3_base_add']:.3f}mm (vs Bear $6.8mm, 8Q hist min $6.0mm, Base $8.6mm, Pass 1B claim '$7.7-$8.2mm'!)")
        print("  ==> Note: ValA > ValP under slower ramps because MOD!T19 anchors to actual S19 ($219.118mm), mechanically lifting future Sub by (v0.4_S18 - new_S18)/qtr unless base adds are also lowered.")
        imm = next(s for s in audit["scenarios"] if s["scenario"].startswith("Immediate"))
        print(f"  ==> Immediate billing H2 FY27 Max=${imm['h2_fy27_max']:.2f}mm vs v0.4=${audit['v04_h2_fy27_max']:.2f}mm -> deferral=${imm['h2_fy27_max'] - audit['v04_h2_fy27_max']:.2f}mm (vs mgmt '$2-$3mm' lag!)")
        print(f"  {'Scenario':58s} | {'Q3Base':>6s} | {'dFY28':>7s} | {'dFY29p':>7s} | {'ValP':>6s} | {'ValA':>6s} | {'EntP':>6s}")
        print("  " + "-" * 112)
        for s in audit["scenarios"]:
            print(
                f"  {s['scenario'][:58]:58s} | {s['implied_q3_base_add']:6.2f} | "
                f"{s['d_fy28']:+7.2f} | {s['d_fy29_pure']:+7.2f} | "
                f"{s['val_t_pure']:6.2f} | {s['val_t_anchored']:6.2f} | {s['entry_pure']:6.2f}"
            )

    if args.json_out:
        payload = {
            "scorecard": sc,
            "preview": prev,
            "entry": entry,
            "level_audit": level_audit,
            "pace_audit": pace_audit,
        }
        args.json_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
