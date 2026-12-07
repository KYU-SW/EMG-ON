"""
공개 실측 데이터로 분석 코드 검증
=========================================================
1) 사람마다 기준값(개인별 기준값)을 그 사람의 train 측정에서 구한다.
   - 안정 기준: train 측정 포락선의 하위 5%
   - 기준 수축: 가장 무거운(2270 g) train 측정 포락선의 상위 95%
   (데이터셋에는 '안정 3초 + 기준 수축 3초' 구간이 따로 없어서 이렇게 대신함)
2) 검출 설정값(시작/끝 기준 %, 최소 수축시간, 이어붙임 간격)은 train 파일로만 고른다.
3) 성능은 한 번도 안 쓴 test 파일로 보고한다. (정답 = 팔꿈치 각도에서 센 반복 횟수)

실행: python eval_real.py "EMG elbow dataset 폴더 경로"
"""
import itertools
import json
import sys

import numpy as np

from emg_sim.analysis import EmgAnalyzer, Params
from emg_sim.real_data import FS_REAL, LOADS, all_trials, angle_reps, load_trial, match_reps

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/data/elbow"


def envelope(emg):
    an = EmgAnalyzer(fs=FS_REAL, input_units="uv")
    out = [an._envelope(emg[i:i + 1000]) for i in range(0, len(emg), 1000)]
    return np.concatenate(out)


def calibrate(subject, cache):
    envs = [cache[(subject, L, "train")] for L in LOADS]
    w = int(0.2 * FS_REAL)
    base = float(np.percentile(np.concatenate([e[w:] for e in envs]), 5))
    ref = float(np.percentile(cache[(subject, 2270, "train")][w:], 95))
    return base, ref


def detect(env, base, ref, params, fs=FS_REAL, step=1):
    """포락선에 상태기계를 돌려 반복을 찾는다. step>1 이면 빠른 탐색용으로 건너뛰며 계산"""
    an = EmgAnalyzer(fs=fs, input_units="uv", params=params)
    an.fs = fs // step                     # 상태기계만 낮은 해상도로 (필터는 쓰지 않음)
    an.set_calibration(base, ref)
    for e in env[::step]:
        an._step(e, an.cal)
        an.n += 1
    res = an.session_result()
    return an, res


def score(rows):
    tp = sum(r["tp"] for r in rows); fp = sum(r["fp"] for r in rows); fn = sum(r["fn"] for r in rows)
    prec = tp / (tp + fp) if tp + fp else 0
    rec = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0
    exact = np.mean([r["det"] == r["truth"] for r in rows])
    mae = np.mean([abs(r["det"] - r["truth"]) for r in rows])
    return dict(tp=tp, fp=fp, fn=fn, precision=prec, recall=rec, f1=f1, exact=exact, mae=mae)


def evaluate(trials, cache, cals, params, step=1):
    rows = []
    for t in trials:
        env = cache[(t.subject, t.load, t.part)]
        base, ref = cals[t.subject]
        an, res = detect(env, base, ref, params, step=step)
        truth = angle_reps(t.angle)
        # step 으로 건너뛴 경우 시간은 그대로(초) 이므로 정답과 비교 가능
        tp, fp, fn = match_reps(an.final_reps(), truth)
        rows.append(dict(subject=t.subject, load=t.load, part=t.part, truth=len(truth),
                         det=res["validReps"], tp=tp, fp=fp, fn=fn, result=res))
    return rows


def main():
    trials = list(all_trials(ROOT))
    cache = {(t.subject, t.load, t.part): envelope(t.emg) for t in trials}
    cals = {s: calibrate(s, cache) for s in range(1, 11)}
    train = [t for t in trials if t.part == "train"]
    test = [t for t in trials if t.part == "test"]

    # ---- train 으로 설정값 고르기 ----
    # --quick: 시간이 오래 걸리는 격자 탐색을 건너뛰고 지난번에 고른 값(0.15/0.10/0.5/0.15)을 씀
    quick = "--quick" in sys.argv
    grid = [] if not quick else [(0, 0, Params(0.15, 0.10, 0.5, 0.15, None), {})]
    for on, off, mn, gap in ([] if quick else itertools.product((0.06, 0.08, 0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4),
                                              (0.03, 0.05, 0.08, 0.1, 0.15, 0.2, 0.25),
                                              (0.3, 0.5, 0.7),
                                              (0.15, 0.3, 0.5))):
        if off >= on:
            continue
        p = Params(on, off, mn, gap, None)
        sc = score(evaluate(train, cache, cals, p, step=10))
        grid.append((sc["f1"], sc["exact"], p, sc))
    grid.sort(key=lambda g: (g[0], g[1]), reverse=True)
    best = grid[0][2]
    print("train 에서 고른 설정:", best)

    # ---- 긴 수축 쪼개기 배율도 train 으로만 고르기 ----
    split_scores = []
    for ratio in (None, 1.5, 1.6, 1.7, 1.8, 2.0, 2.5):
        p = Params(best.on_frac, best.off_frac, best.min_active_sec, best.merge_gap_sec, ratio)
        sc = score(evaluate(train, cache, cals, p))
        split_scores.append((sc["f1"], sc["exact"], ratio))
        print("  train 쪼개기 배율 %-4s: F1 %.3f, 횟수 일치 %.0f%%" % (ratio, sc["f1"], sc["exact"] * 100))
    split_scores.sort(key=lambda g: (g[0], g[1]), reverse=True)
    best_split = Params(best.on_frac, best.off_frac, best.min_active_sec, best.merge_gap_sec, split_scores[0][2])
    print("train 에서 고른 쪼개기 배율:", split_scores[0][2])

    default = Params(0.30, 0.20, 0.5, 0.15, None)
    out = {}
    for name, p in (("초기 설정(시뮬레이터 기준)", default), ("train으로 고른 설정", best),
                    ("train으로 고른 설정 + 긴 수축 쪼개기", best_split)):
        rows = evaluate(test, cache, cals, p)
        sc = score(rows)
        out[name] = dict(params=p.__dict__, score=sc, rows=rows)
        print(f"\n[test] {name}: {p}")
        print("  정밀도 %.3f  재현율 %.3f  F1 %.3f  | 횟수 정확히 일치 %.0f%%  횟수 평균오차 %.2f회"
              % (sc["precision"], sc["recall"], sc["f1"], sc["exact"] * 100, sc["mae"]))
        for L in LOADS:
            s2 = score([r for r in rows if r["load"] == L])
            print("   무게 %4d g: F1 %.3f, 일치 %.0f%%, 평균오차 %.2f회" % (L, s2["f1"], s2["exact"] * 100, s2["mae"]))
    rows = out["train으로 고른 설정 + 긴 수축 쪼개기"]["rows"]
    print("\n파일별 (test, 고른 설정): 사람 무게 | 정답 검출 | 맞음 과검출 놓침 | 평균유지 평균이완")
    for r in rows:
        res = r["result"]
        print(f"  {r['subject']:2d} {r['load']:5d} | {r['truth']:3d} {r['det']:3d} | {r['tp']:3d} {r['fp']:3d} {r['fn']:3d} | {res['avgHold']:.2f} {res['avgRest']:.2f}")
    json.dump({k: {"params": v["params"], "score": v["score"],
                   "rows": [{kk: vv for kk, vv in r.items()} for r in v["rows"]]} for k, v in out.items()},
              open("out/real_eval.json", "w"), ensure_ascii=False, indent=1, default=float)


if __name__ == "__main__":
    main()
