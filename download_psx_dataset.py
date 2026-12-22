"""
Pakistan Stock Exchange (PSX) Historical Dataset Downloader & Updater
Created and Maintained by: Muhammad Wasif
GitHub: https://github.com/Muhammad-Wasif
Repository: https://github.com/Muhammad-Wasif/PSX-Stock-Market-Dataset

Update behaviour (fixed 2026-12-22):
- Existing CSVs are MERGED with freshly scraped rows, never skipped from cache
  (the old version returned cached files, so it never actually updated).
- PSX only serves a rolling ~10-year window, so merging also preserves the
  oldest history that the source no longer returns.
- Rows for the current (possibly intraday, incomplete) session are excluded;
  only completed sessions are written. Cutoff is Asia/Karachi time: today's
  session counts as completed only from 17:00 PKT (after market close).
- Overlapping dates take the fresh values, because a previous run may have
  captured the last day intraday as a partial snapshot.
"""
import os, re, sys, time
from datetime import datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import psxdata

AUTHOR = "Muhammad Wasif"
if sys.stdout.encoding != "utf-8":
    try: sys.stdout.reconfigure(encoding="utf-8")
    except Exception: pass

base_dir = os.path.dirname(os.path.abspath(__file__))
stocks_dir = os.path.join(base_dir, "stocks")
indices_dir = os.path.join(base_dir, "indices")
metadata_dir = os.path.join(base_dir, "metadata")
combined_dir = os.path.join(base_dir, "combined")
for d in (stocks_dir, indices_dir, metadata_dir, combined_dir):
    os.makedirs(d, exist_ok=True)

COLUMNS = ["company_name", "symbol", "date", "open", "high", "low", "close", "volume", "is_anomaly"]

def clean_company_name(name):
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name.replace("-", " ").replace("_", " "))
    return re.sub(r"\s+", " ", cleaned).strip()

def flag_anomalies(df):
    df = df.copy()
    df["is_anomaly"] = ((df["low"] > df["open"]) | (df["low"] > df["close"]) |
                        (df["open"] > df["high"]) | (df["close"] > df["high"]) | (df["volume"] < 0))
    return df

def main():
    print(f"=== PSX Historical Dataset Updater by {AUTHOR} ===")
    now_pkt = datetime.now(ZoneInfo("Asia/Karachi"))
    last_completed = now_pkt.date() if now_pkt.time() >= dtime(17, 0) else now_pkt.date() - timedelta(days=1)
    cutoff = pd.Timestamp(last_completed)
    print(f"Karachi time {now_pkt:%Y-%m-%d %H:%M}; including sessions up to {last_completed}")
    mapping_path = os.path.join(metadata_dir, "PSX_Company_Name_To_Symbol_Mapping.csv")
    if os.path.exists(mapping_path):
        m = pd.read_csv(mapping_path)
        entries = list(zip(m["symbol"], m["full_company_name"]))
    else:
        kse100 = psxdata.indices("KSE100")
        kse100.to_csv(os.path.join(indices_dir, "KSE100_Constituents.csv"), index=False)
        entries = [(re.sub(r"(XD|XB|XR)$", "", s.strip()), clean_company_name(n))
                   for s, n in zip(kse100["symbol"], kse100["name"])]
    seen, unique = set(), []
    for sym, name in entries:
        if sym not in seen:
            seen.add(sym); unique.append((sym, name))
    print(f"Total PSX ticker series to update: {len(unique)}")
    all_dfs, failures = [], []
    for i, (symbol, full_name) in enumerate(unique, 1):
        csv_path = os.path.join(stocks_dir, f"{full_name}.csv")
        old = pd.read_csv(csv_path, parse_dates=["date"]) if os.path.exists(csv_path) else pd.DataFrame(columns=COLUMNS)
        try:
            fresh = psxdata.stocks(symbol)
        except Exception as exc:
            failures.append((symbol, repr(exc)))
            print(f"[{i:03d}/{len(unique)}] {symbol}: FETCH FAILED, kept old")
            if not old.empty: all_dfs.append(old.assign(date=old["date"].dt.strftime("%Y-%m-%d")))
            continue
        if fresh is None or fresh.empty:
            failures.append((symbol, "empty response"))
            if not old.empty: all_dfs.append(old.assign(date=old["date"].dt.strftime("%Y-%m-%d")))
            continue
        fresh = fresh.copy(); fresh["date"] = pd.to_datetime(fresh["date"])
        fresh = fresh[fresh["date"] <= cutoff]  # completed sessions only
        fresh.insert(0, "symbol", symbol); fresh.insert(0, "company_name", full_name)
        fresh = flag_anomalies(fresh)
        merged = pd.concat([old, fresh[COLUMNS]], ignore_index=True)
        merged = merged.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
        merged["date"] = merged["date"].dt.strftime("%Y-%m-%d")
        merged.to_csv(csv_path, index=False); all_dfs.append(merged)
        print(f"[{i:03d}/{len(unique)}] {symbol}: {len(old)} -> {len(merged)} rows, latest {merged['date'].max()}")
        time.sleep(0.05)
    if len(failures) > max(10, len(unique) // 5):
        print(f"\nToo many fetch failures ({len(failures)}/{len(unique)}); refusing to publish a partial update.")
        sys.exit(1)
    if all_dfs:
        combined = pd.concat(all_dfs, ignore_index=True)
        combined = combined[["symbol", "date", "open", "high", "low", "close", "volume", "is_anomaly"]].sort_values(["symbol", "date"])
        out = os.path.join(combined_dir, "PSX_KSE100_Full_Historical_Daily.csv")
        combined.to_csv(out, index=False)
        print(f"\nSaved combined dataset: {out} ({len(combined):,} rows)")
    if failures: print("\nFailures (old data kept):", failures)

if __name__ == "__main__":
    main()
