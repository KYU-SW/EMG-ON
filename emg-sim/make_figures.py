"""검증 그림 만들기: docs/real_data_detection.png"""
import numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
plt.rcParams["font.family"] = "Noto Sans CJK KR"; plt.rcParams["axes.unicode_minus"] = False
from emg_sim.real_data import RealStore, angle_reps, FS_REAL
from emg_sim.analysis import EmgAnalyzer

R = RealStore("data/elbow_biceps.npz")
cases = [(3, 1360), (8, 2270), (5, 1360)]
fig, axs = plt.subplots(len(cases), 1, figsize=(14, 10))
for ax, (s, L) in zip(axs, cases):
    t = R.trial(s, L, "test"); an = EmgAnalyzer(fs=FS_REAL, input_units="uv"); an.set_calibration(*R.cal[s])
    envs = []
    for i in range(0, len(t.emg), 100):
        an.feed(t.emg[i:i + 100]); envs.append(an.last_env)
    env = np.concatenate(envs); res = an.session_result(); tt = np.arange(len(env)) / FS_REAL
    ref = an.cal.ref_uv
    ax.plot(tt, env / ref * 100, color="#e07a1f", lw=1, label="이두근 근활성 (개인 기준 수축 대비 %)")
    ax2 = ax.twinx(); ax2.plot(np.arange(len(t.angle)) / FS_REAL, t.angle, color="#2a6fdb", lw=.9, alpha=.7, label="팔꿈치 각도 (정답용)")
    ax2.set_ylabel("각도(도)", color="#2a6fdb")
    ax.axhline(an.cal.thr_on / ref * 100, color="#c0392b", ls="--", lw=1, label="수축 시작 기준")
    ax.axhline(an.cal.thr_off / ref * 100, color="#c0392b", ls=":", lw=1, label="수축 끝 기준")
    for r in an.final_reps():
        if r.valid: ax.axvspan(r.start, r.end, color="#2ecc71", alpha=.22, lw=0)
    truth = angle_reps(t.angle)
    title = "잘 맞는 예" if res["validReps"] == len(truth) else ("더 많이 센 예" if res["validReps"] > len(truth) else "덜 센 예 (쉬지 않고 이어서 함)")
    for (_, pk, _) in truth: ax2.plot(pk / FS_REAL, t.angle[pk], "v", color="#2a6fdb", ms=6)
    ax.set_title(f"{title}: 사람 {s}, 무게 {L} g — 각도로 센 정답 {len(truth)}회 / EMG로 검출 {res['validReps']}회 "
                 f"(평균 수축 {res['avgHold']}초, 평균 이완 {res['avgRest']}초)", loc="left", fontsize=11)
    ax.set_ylabel("근활성 (%)"); ax.set_ylim(0, max(120, np.percentile(env / ref * 100, 99.5)))
    if ax is axs[0]:
        h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
        ax.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=8, ncol=2)
axs[-1].set_xlabel("시간 (초)")
fig.suptitle("공개 실측 데이터(Zenodo EMG elbow dataset)로 반복 검출 확인 — 초록: EMG로 찾은 수축, ▼: 각도로 센 정답", fontsize=12)
fig.tight_layout(); fig.savefig("docs/real_data_detection.png", dpi=120)
print("docs/real_data_detection.png")
