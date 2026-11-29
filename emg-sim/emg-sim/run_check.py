"""시나리오별로 '정답 vs 분석 결과'를 비교한다. (센서 없이 분석이 맞게 되는지 확인)"""
import sys, numpy as np
from emg_sim.simulator import build_session, SCENARIOS
from emg_sim.analysis import analyze_session

rows=[]
for sc in SCENARIOS:
    for seed in range(5):
        s = build_session(sc, seed)
        an = analyze_session(s)
        r = an.session_result()
        tv = [x for x in s.truth_reps if x["valid"]]
        t_hold = np.mean([x["hold"] for x in tv]) if tv else 0
        t_rest = np.mean([x["sec"] for x in s.truth_rests]) if s.truth_rests else 0
        k=max(1,min(3,len(tv)//2)); 
        t_early=np.mean([x["amp"] for x in tv[:k]])*100 if tv else 0
        t_late=np.mean([x["amp"] for x in tv[-k:]])*100 if tv else 0
        rows.append((sc,seed,len(tv),r["validReps"],t_hold,r["avgHold"],t_rest,r["avgRest"],t_early,r["earlyActivation"],t_late,r["lateActivation"]))
print(f'{"시나리오":10s}{"seed":>4s} | 유효반복 정답/분석 | 유지 정답/분석 | 이완 정답/분석 | 초반% 정답/분석 | 후반% 정답/분석')
for r in rows:
    print(f'{r[0]:10s}{r[1]:4d} | {r[2]:6d} /{r[3]:3d}      | {r[4]:5.2f} /{r[5]:5.2f}  | {r[6]:5.2f} /{r[7]:5.2f}  | {r[8]:5.0f} /{r[9]:4d}    | {r[10]:5.0f} /{r[11]:4d}')
a=np.array([[r[2],r[3],r[4],r[5],r[6],r[7],r[8],r[9],r[10],r[11]] for r in rows],float)
print("\n전체 평균 오차(분석-정답):")
print(" 유효 반복 횟수 일치율: %.0f%%"%(100*np.mean(a[:,0]==a[:,1])))
print(" 유지시간 평균 절대오차: %.2f 초"%np.mean(np.abs(a[:,2]-a[:,3])))
m=a[:,4]>0
print(" 이완시간 평균 절대오차: %.2f 초"%np.mean(np.abs(a[m,4]-a[m,5])))
print(" 초반 활성도 평균 절대오차: %.1f %%p"%np.mean(np.abs(a[:,6]-a[:,7])))
print(" 후반 활성도 평균 절대오차: %.1f %%p"%np.mean(np.abs(a[:,8]-a[:,9])))
