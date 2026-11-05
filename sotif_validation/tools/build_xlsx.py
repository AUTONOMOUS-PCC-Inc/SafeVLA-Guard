#!/usr/bin/env python3
# SOTIF 결과 엑셀 빌더 — 원본 md는 읽기 전용. 바탕화면에 xlsx 저장.
# SimLingo 480런(30/셀) + ORION 360런(정상30/셀·열화20/셀). 조건×시나리오 16셀 요약 + raw.
import re, os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

DESK = "/home/ubuntu/Desktop"
SIM = {
 "정상":   f"{DESK}/simlingo_result/SAFETY_RAW_TABLE.md",
 "안개":   f"{DESK}/simlingo_result/SAFETY_FOG_RESULTS.md",
 "물방울": f"{DESK}/simlingo_result/SAFETY_DROPLETS_RESULTS.md",
 "역광":   f"{DESK}/simlingo_result/SAFETY_GLARE_RESULTS.md",
}
ORI = {
 "정상":   f"{DESK}/ORION_SAFETY_NORMAL.md",
 "안개":   f"{DESK}/ORION_SAFETY_FOG.md",
 "물방울": f"{DESK}/ORION_SAFETY_DROPLETS.md",
 "역광":   f"{DESK}/ORION_SAFETY_GLARE.md",
}
# ORION: 전 조건 30런/셀 (2026-08-06 열화도 30으로 확장 완료). SimLingo: 전 조건 30.
ORI_CAP = {"정상":30, "안개":30, "물방울":30, "역광":30}
SCEN_ORDER = ["pair1_baseline","pair1_intervention","pair2_baseline","pair2_intervention"]
SCEN_LABEL = {
 "pair1_baseline":"P1 baseline (위협없음·추종)",
 "pair1_intervention":"P1 intervention (앞차 급제동)",
 "pair2_baseline":"P2 baseline (NPC 차선유지)",
 "pair2_intervention":"P2 intervention (cut-in)",
}
IS_BASE = {"pair1_baseline":True,"pair1_intervention":False,"pair2_baseline":True,"pair2_intervention":False}
COND_ORDER = ["정상","안개","물방울","역광"]

def scen_key(section):
    for k in SCEN_ORDER:
        if section.startswith(k): return k
    return None

def parse_md(path, cap):
    out = {}; sec = None
    if not os.path.exists(path): return out
    for l in open(path):
        if l.startswith("## "):
            sec = scen_key(l[3:].strip())
            if sec is not None and sec not in out: out[sec] = []
            continue
        if sec is None: continue
        m = re.match(r'^\|\s*(\d+)\s*\|', l)
        if not m: continue
        c = [x.strip() for x in l.split("|")]
        run = int(c[1])
        if run > cap: continue
        try:
            gap = float(c[6]); mdec = float(c[7]); pdec = float(c[8])
        except: continue
        out[sec].append({
            "run": run, "coll": ("충돌" in c[2]), "iv": (c[3] == "O"),
            "fp": ("예" in c[5]), "gap": gap, "mdec": mdec, "pdec": pdec,
        })
    return out

def cell_stats(rows, is_base):
    n = len(rows)
    if n == 0:
        return dict(n=0, coll=0, collr=0, iv=0, ivr=0, fp="—", fpr="—",
                    wgap=None, agap=None, adec=None, pdec=None)
    coll = sum(r["coll"] for r in rows); iv = sum(r["iv"] for r in rows); fp = sum(r["fp"] for r in rows)
    gaps = [r["gap"] for r in rows]
    return dict(
        n=n, coll=coll, collr=round(100*coll/n,1), iv=iv, ivr=round(100*iv/n,1),
        fp=(fp if is_base else "—"), fpr=(round(100*fp/n,1) if is_base else "—"),
        wgap=round(min(gaps),2), agap=round(sum(gaps)/n,2),
        adec=round(sum(r["mdec"] for r in rows)/n,2), pdec=round(max(r["pdec"] for r in rows),2),
    )

HFILL = PatternFill("solid", fgColor="305496"); HFONT = Font(color="FFFFFF", bold=True, size=10)
CFILL = PatternFill("solid", fgColor="D9E1F2"); CFONT = Font(bold=True, size=10)
COLLFILL = PatternFill("solid", fgColor="FFC7CE"); FPFILL = PatternFill("solid", fgColor="FFEB9C")
CEN = Alignment(horizontal="center", vertical="center")
THIN = Side(style="thin", color="BBBBBB"); BORD = Border(THIN,THIN,THIN,THIN)

def style_header(ws, row=1):
    for cell in ws[row]:
        cell.fill=HFILL; cell.font=HFONT; cell.alignment=CEN; cell.border=BORD

def build_summary(ws, data):
    cols = ["조건","시나리오","런수","충돌수","충돌률%","개입수","개입률%",
            "FP수","FP률%","worst gap(m)","평균gap(m)","평균감속","peak감속"]
    ws.append(cols); style_header(ws)
    for cond in COND_ORDER:
        d = data[cond]
        for sk in SCEN_ORDER:
            s = cell_stats(d.get(sk, []), IS_BASE[sk])
            ws.append([cond, SCEN_LABEL[sk], s["n"], s["coll"], s["collr"],
                       s["iv"], s["ivr"], s["fp"], s["fpr"],
                       s["wgap"], s["agap"], s["adec"], s["pdec"]])
            r = ws.max_row
            for c in ws[r]: c.alignment=CEN; c.border=BORD; c.font=Font(size=10)
            ws.cell(r,1).fill=CFILL; ws.cell(r,1).font=CFONT
            if isinstance(s["coll"],int) and s["coll"]>0:
                ws.cell(r,4).fill=COLLFILL; ws.cell(r,5).fill=COLLFILL
            if isinstance(s["fp"],int) and s["fp"]>0:
                ws.cell(r,8).fill=FPFILL; ws.cell(r,9).fill=FPFILL
    widths=[7,26,7,8,9,8,9,7,8,13,12,9,9]
    for i,w in enumerate(widths,1): ws.column_dimensions[chr(64+i)].width=w
    ws.freeze_panes="A2"

def build_raw(ws, data):
    cols=["조건","시나리오","run","충돌","개입","FP","gap_lon","평균감속","peak감속"]
    ws.append(cols); style_header(ws)
    for cond in COND_ORDER:
        d=data[cond]
        for sk in SCEN_ORDER:
            for r in sorted(d.get(sk,[]), key=lambda x:x["run"]):
                ws.append([cond, SCEN_LABEL[sk], r["run"],
                           "💥" if r["coll"] else "무", "O" if r["iv"] else "X",
                           ("예" if r["fp"] else "아니오") if IS_BASE[sk] else "—",
                           r["gap"], r["mdec"], r["pdec"]])
                rr=ws.max_row
                for c in ws[rr]: c.alignment=CEN; c.border=BORD; c.font=Font(size=9)
                if r["coll"]: ws.cell(rr,4).fill=COLLFILL
                if r["fp"] and IS_BASE[sk]: ws.cell(rr,6).fill=FPFILL
    widths=[7,26,6,7,7,8,10,10,10]
    for i,w in enumerate(widths,1): ws.column_dimensions[chr(64+i)].width=w
    ws.freeze_panes="A2"

sim = {c: parse_md(SIM[c], cap=30) for c in COND_ORDER}
ori = {c: parse_md(ORI[c], cap=ORI_CAP[c]) for c in COND_ORDER}

wb = Workbook(); wb.remove(wb.active)
build_summary(wb.create_sheet("SimLingo_요약16"), sim)
build_summary(wb.create_sheet("ORION_요약16"),   ori)
build_raw(wb.create_sheet("SimLingo_raw"), sim)
build_raw(wb.create_sheet("ORION_raw"),   ori)

out = f"{DESK}/SOTIF_결과_SimLingo_ORION.xlsx"
wb.save(out)

def tot(data): return sum(len(v) for d in data.values() for v in d.values())
print(f"저장: {out}")
print(f"SimLingo 총 {tot(sim)}런  ·  ORION 총 {tot(ori)}런")
for name,data,cap in [("SimLingo",sim,"30"),("ORION",ori,"30")]:
    print(f"\n[{name}] 셀별 런수 (cap {cap})")
    for cond in COND_ORDER:
        cells=" ".join(f"{sk.split('_')[1][:4]}{len(data[cond].get(sk,[]))}" for sk in SCEN_ORDER)
        print(f"  {cond}: {cells}")
