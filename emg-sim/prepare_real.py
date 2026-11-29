"""원본 데이터셋 폴더 → data/elbow_biceps.npz (서버가 읽는 압축 파일)
실행: python prepare_real.py "압축 푼 EMG elbow dataset 폴더" """
import os, sys
from emg_sim.real_data import build_npz
root = sys.argv[1]
os.makedirs("data", exist_ok=True)
build_npz(root, "data/elbow_biceps.npz")
print("완료: data/elbow_biceps.npz")
