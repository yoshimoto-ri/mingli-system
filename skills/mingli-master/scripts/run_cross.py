#!/usr/bin/env python3
"""交叉流程一次跑完(mingli-master 第三步 1~4):
1. calendar-converter 邊界對照
2. ziwei 中州層 + 欽天飛化層(--flying 固定開啟)
3. western-astrology 本命:時辰頭、輸入時間、時辰尾三盤 → 時辰敏感度
4. western-astrology 年度行運

用法:
python3 run_cross.py --date "1985-03-20 10:30" --tz Asia/Taipei --lat 25.04 --lon 121.56 \
    --gender 男 --year 2027 [--target 2027-06-01] [--out /path/result.json]

任一步失敗 → 執行紀錄標「失敗」,結束碼 1,不可進入解讀。
"""
import argparse, json, subprocess, sys
from datetime import datetime, timedelta
from pathlib import Path

def _skills_dir():
    for base in (Path(__file__).absolute().parents[2], Path(__file__).resolve().parents[2]):
        if (base / "ziwei").is_dir():
            return base
    sys.exit("找不到 ziwei/western-astrology/calendar-converter(須與 mingli-master 同層)")


SKILLS = _skills_dir()
CAL = SKILLS / "calendar-converter" / "scripts" / "convert.py"
ZW = SKILLS / "ziwei" / "scripts" / "chart.py"
NATAL = SKILLS / "western-astrology" / "scripts" / "natal.py"
TRANS = SKILLS / "western-astrology" / "scripts" / "transits.py"
FMT = "%Y-%m-%d %H:%M"


def run(script, args):
    p = subprocess.run([sys.executable, str(script), *args],
                       capture_output=True, text=True, cwd=str(script.parent.parent))
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[-800:] or "無輸出")
    out = p.stdout
    return json.loads(out[out.index("{"):])


def shichen_window(tst, clock):
    """回傳該時辰(真太陽時)頭尾對應的鐘錶時間。"""
    offset = tst - clock
    h = tst.hour
    start_h = h if h % 2 == 1 else h - 1
    start = tst.replace(minute=0, second=0)
    start = start.replace(hour=23) - timedelta(days=1) if start_h < 0 else start.replace(hour=start_h)
    end = start + timedelta(minutes=119)
    return start - offset, end - offset


def brief(n):
    pl = {p["行星"]: {"位置": p["位置"], "宮位": p["宮位"], "逆行": p.get("逆行")}
          for p in n.get("行星", [])}
    return {"上升": n.get("上升ASC"), "天頂": n.get("天頂MC"), "行星": pl}


def sign(pos):
    return pos[:2] if pos else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--tz", required=True)
    ap.add_argument("--lat", type=float, required=True)
    ap.add_argument("--lon", type=float, required=True)
    ap.add_argument("--gender", choices=["男", "女"], required=True)
    ap.add_argument("--year", type=int, required=True, help="行運年度")
    ap.add_argument("--target", help="紫微運限目標日 YYYY-MM-DD,預設今天")
    ap.add_argument("--out", help="完整結果寫入此 JSON 檔")
    a = ap.parse_args()

    log, res = [], {}

    def step(name, fn):
        try:
            res[name] = fn()
            log.append({"步驟": name, "狀態": "✓"})
            return res[name]
        except Exception as e:  # noqa
            log.append({"步驟": name, "狀態": "失敗", "原因": str(e)})
            return None

    geo = ["--tz", a.tz, "--lat", str(a.lat), "--lon", str(a.lon)]

    cal = step("1 邊界對照", lambda: run(CAL, ["--date", a.date, "--tz", a.tz,
                                             "--lon", str(a.lon), "--lat", str(a.lat)]))
    zargs = ["--date", a.date, "--tz", a.tz, "--lon", str(a.lon), "--gender", a.gender, "--flying"]
    if a.target:
        zargs += ["--target", a.target]
    step("2 紫微中州層+飛化層", lambda: run(ZW, zargs))

    def sens():
        clock = datetime.strptime(a.date, FMT)
        tst = datetime.strptime(cal["真太陽時"], FMT)
        s, e = shichen_window(tst, clock)
        charts = {}
        for label, t in [("時辰頭", s), ("輸入時間", clock), ("時辰尾", e)]:
            charts[label] = {"鐘錶時間": t.strftime(FMT),
                             **brief(run(NATAL, ["--date", t.strftime(FMT), *geo]))}
        h, m, t = charts["時辰頭"], charts["輸入時間"], charts["時辰尾"]
        changes = []
        for k in ("上升", "天頂"):
            if len({sign(h[k]), sign(m[k]), sign(t[k])}) > 1:
                changes.append(f"{k}換座:{h[k]} → {m[k]} → {t[k]}")
        for p in m["行星"]:
            houses = [c["行星"][p]["宮位"] for c in (h, m, t)]
            signs = [sign(c["行星"][p]["位置"]) for c in (h, m, t)]
            if len(set(signs)) > 1:
                changes.append(f"{p}換座:{'/'.join(signs)}")
            if len(set(houses)) > 1:
                changes.append(f"{p}換宮:{'/'.join(map(str, houses))}")
        return {"說明": "同一時辰內會變動的項目 → 依賴這些宮位的結論須降權",
                "變動項目": changes or ["無"], "三盤": charts}

    if cal:
        step("3 占星本命+時辰敏感度", sens)
    else:
        log.append({"步驟": "3 占星本命+時辰敏感度", "狀態": "失敗", "原因": "邊界對照失敗,無真太陽時"})
    step("4 年度行運", lambda: run(TRANS, ["--date", a.date, *geo, "--year", str(a.year)]))

    # 閘門
    gates = []
    if cal:
        risk = cal.get("邊界對照", {}).get("摘要", {}).get("時間精度風險", "無")
        if risk and risk != "無":
            gates.append(f"時間精度風險:{risk} → 報告基本資料須列出;警示項先確認出生時間或兩案並看")
    z = res.get("2 紫微中州層+飛化層")
    if z:
        if z.get("交叉驗證", {}).get("結果") != "通過":
            gates.append("紫微交叉驗證未通過 → 禁止解盤")
        if z.get("時辰交界警示"):
            gates.append(f"紫微時辰交界警示:{z['時辰交界警示']}")

    ok = all(x["狀態"] == "✓" for x in log)
    summary = {
        "執行紀錄": log,
        "閘門": gates or ["無"],
        "下一步(不可省略)": [
            "5 訊號總表:列出四個來源的所有訊號(含不一致者,不可刪)",
            "6 分級 A/B/C:不一致的大事找第三方證據(飛化入/沖、本命結構、時間吻合、反覆過境、日月食)",
            "7 四欄輸出:可能發生什麼/時間窗/要注意/機會",
            "8 白話轉譯 → 9 存檔(測試資料跳過)",
        ],
        "可進入解讀": ok and not any("禁止" in g for g in gates),
    }
    full = {**summary, "結果": res}
    if a.out:
        Path(a.out).write_text(json.dumps(full, ensure_ascii=False, indent=1), encoding="utf-8")
        summary["完整結果"] = a.out
        summary["時辰敏感度"] = (res.get("3 占星本命+時辰敏感度") or {}).get("變動項目")
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(full, ensure_ascii=False, indent=1))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
