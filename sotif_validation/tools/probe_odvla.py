"""OpenDriveVLA 도메인갭 프로브 (Step 2-2 핵심 실험).

CARLA UniAD 가 만든 브리지 파일(`uniad_pth` + ego 이력)을 OpenDriveVLA 에 넣어
**궤적이 말이 되는지**를 확인한다. CARLA closed-loop 에이전트를 만들기 전에,
가장 싼 비용으로 "nuScenes 학습 모델이 CARLA 표현을 이해하는가"를 판정하는 것이 목적.

판정 기준:
  - 파싱 가능한 6점 궤적이 나오는가?
  - x(전방)가 단조증가하는가? (직진 시나리오이므로 앞으로 가야 정상)
  - 속도 스케일이 맞는가? (ego 실제 속도 ~4.5 m/s → 0.5초 간격이면 점당 ~2.2m)
  - y(횡방향)가 발산하지 않는가? (직진이므로 |y| 작아야 정상)

실행: odvla env 에서
  python probe_odvla.py --bridge-dir /tmp/uniad_bridge --ckpt <경로> [--n 5]
"""
import argparse
import glob
import os
import re
import sys

ODVLA_ROOT = "/home/ubuntu/OpenDriveVLA"


def parse_traj(text):
    """'<traj_start>[(x1,y1),...]<traj_end>' 형태에서 (x,y) 6점 추출."""
    pts = re.findall(r"\(\s*(-?\d+\.?\d*)\s*,\s*(-?\d+\.?\d*)\s*\)", text)
    return [(float(a), float(b)) for a, b in pts]


def build_prompt(ego_hist, mission="keep forward"):
    """OpenDriveVLA 프롬프트 재현 (build_llava_conversation.py 형식).

    과거 궤적 4점 = 최근 2초를 0.5초 간격으로 샘플. CARLA 20Hz 이므로 10틱 간격.
    좌표계: ego 기준 상대좌표(전방 x, 좌 y). yaw 로 회전 변환.
    """
    import math
    from llava.constants import (DEFAULT_SCENE_START_TOKEN, DEFAULT_SCENE_TOKEN, DEFAULT_SCENE_END_TOKEN,
                                 DEFAULT_TRACK_START_TOKEN, DEFAULT_TRACK_TOKEN, DEFAULT_TRACK_END_TOKEN,
                                 DEFAULT_MAP_START_TOKEN, DEFAULT_MAP_TOKEN, DEFAULT_MAP_END_TOKEN,
                                 DEFAULT_TRAJ_TOKEN)

    x0, y0, yaw0, spd = ego_hist[-1]
    c, s = math.cos(math.radians(-yaw0)), math.sin(math.radians(-yaw0))

    def rel(i):
        """ego 기준 상대좌표를 **nuScenes 규약 (횡, 전방)** 으로 반환.

        ★실험으로 확정: 모델 출력의 **두 번째 성분이 전방 거리**다
        (3초 예측이 (0,2.56)→(0.09,15.88), ego 5m/s×3s=15m 와 일치).
        전방을 첫 성분에 넣으면 OOD 입력이 되어 (0,0) 축퇴 출력이 나온다.
        또 과거궤적은 **과거→현재 순의 양수 누적**이어야 한다(음수 누적이면 축퇴).
        """
        xh, yh = ego_hist[i][0], ego_hist[i][1]
        dx, dy = xh - x0, yh - y0
        fwd = dx * c - dy * s      # 전방 성분
        lat = dx * s + dy * c      # 횡 성분
        return (lat, fwd)

    n = len(ego_hist)
    idx = [max(0, n - 1 - k) for k in (30, 20, 10, 0)]   # 1.5s,1.0s,0.5s,0s 전 (20Hz)
    raw = [rel(i) for i in idx]
    # 과거→현재 순의 **양수 누적**으로 변환(가장 오래된 점을 원점으로).
    # 현재를 원점으로 두면 전방 성분이 음수가 되어 모델이 축퇴 출력을 낸다.
    lat0, fwd0 = raw[0]
    pts = [(lat - lat0, fwd - fwd0) for lat, fwd in raw]
    his = "[" + ",".join(f"({a:.2f},{b:.2f})" for a, b in pts) + "]"

    # ★ Ego states 는 원본(build_llava_conversation.generate_user_message)의
    # 6개 항목 구조를 그대로 재현해야 한다. 단순히 "speed X m/s" 로 넣으면
    # 학습 분포와 형식이 달라 모델이 축퇴된 출력을 낼 수 있다.
    # nuScenes 원본은 0.5초 간격 프레임 기준이라 vx,vy 에 *0.5 를 곱해 저장한다
    # (즉 "0.5초 동안의 변위"). 우리도 동일 스케일로 맞춘다.
    dt = 0.5
    vx = 0.0                           # (횡, 전방) 규약: 첫 성분은 횡방향
    vy = spd * dt                      # 전방 속도 × 0.5s
    # v_yaw: 최근 두 샘플의 yaw 변화율 (rad/s)
    if n >= 11:
        dyaw = math.radians(ego_hist[-1][2] - ego_hist[-11][2])
        dyaw = (dyaw + math.pi) % (2 * math.pi) - math.pi
        v_yaw = dyaw / dt
    else:
        v_yaw = 0.0
    # ax, ay: 변위의 차분(원본은 gt_ego_his_diff 의 차분)
    p_now, p_1, p_2 = rel(idx[3]), rel(idx[2]), rel(idx[1])
    ax = (p_now[0] - p_1[0]) - (p_1[0] - p_2[0])
    ay = (p_now[1] - p_1[1]) - (p_1[1] - p_2[1])
    cx, cy = 0.0, 0.0                  # can bus (원본 lcf_feat[2],[3]) — CARLA 대응값 없음
    vhead = spd * dt                   # heading speed × 0.5s
    steering = 0.0                     # Kappa (직진)

    ego_msg = (f"- Velocity (vx,vy): ({vx:.2f},{vy:.2f})"
               f" - Heading Angular Velocity (v_yaw): ({v_yaw:.2f})"
               f" - Acceleration (ax,ay): ({ax:.2f},{ay:.2f})"
               f" - Can Bus: ({cx:.2f},{cy:.2f})"
               f" - Heading Speed: ({vhead:.2f})"
               f" - Steering: ({steering:.2f})")
    return (
        f"Scene information: {DEFAULT_SCENE_START_TOKEN}{DEFAULT_SCENE_TOKEN}{DEFAULT_SCENE_END_TOKEN}\n"
        f"Object-wise tracking information: {DEFAULT_TRACK_START_TOKEN}{DEFAULT_TRACK_TOKEN}{DEFAULT_TRACK_END_TOKEN}\n"
        f"Map information: {DEFAULT_MAP_START_TOKEN}{DEFAULT_MAP_TOKEN}{DEFAULT_MAP_END_TOKEN}\n"
        f"Ego states: {ego_msg}\n"
        f"Historical trajectory (last 2 seconds): {his}\n"
        f"Mission goal: {mission}\n"
        f"Planning trajectory: {DEFAULT_TRAJ_TOKEN}"
    ), his, spd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge-dir", default="/tmp/uniad_bridge")
    ap.add_argument("--ckpt", default=ODVLA_ROOT + "/checkpoints/OpenDriveVLA-0.5B")
    ap.add_argument("--n", type=int, default=5, help="검사할 틱 수")
    args = ap.parse_args()

    sys.path.insert(0, ODVLA_ROOT)
    os.chdir(ODVLA_ROOT)

    import torch
    from llava.model.builder import load_pretrained_model
    from llava.mm_utils import tokenizer_uniad_token

    print("[1/3] 모델 로드:", args.ckpt, flush=True)
    # attn_implementation="eager": 기본값이 flash_attention_2 라 flash_attn 미설치 시 ImportError.
    # 프로브는 성능이 아니라 "궤적이 말이 되는지"만 보므로 eager 로 충분하다.
    tokenizer, model, _, _ = load_pretrained_model(
        args.ckpt, None, "llava_qwen", device_map="cuda",
        attn_implementation="eager")
    model.eval()
    print("    OK", flush=True)

    files = sorted(glob.glob(os.path.join(args.bridge_dir, "*.pth")))
    if not files:
        print("브리지 파일 없음:", args.bridge_dir); return
    # 초반 틱은 이력이 짧으니 중반 이후에서 균등 샘플
    picks = files[len(files) // 3:: max(1, (len(files) - len(files) // 3) // args.n)][:args.n]
    print(f"[2/3] 브리지 {len(files)}개 중 {len(picks)}개 검사\n", flush=True)

    print("[3/3] 결과", flush=True)
    ok = 0
    _shown = False
    for f in picks:
        d = torch.load(f, map_location="cuda")
        prompt, his, spd = build_prompt(d["ego_hist"])
        # ★ raw 프롬프트를 그대로 넣으면 모델이 빈 문자열을 뱉는다.
        # 원본(nuscenes_llava_dataset.py:259)은 `llava.train.train.preprocess` 로
        # **대화 템플릿**을 적용해 input_ids 를 만든다. 그 경로를 그대로 재현한다.
        from llava.train.train import preprocess
        conv = [[{"from": "human", "value": prompt},
                 {"from": "gpt", "value": ""}]]
        ids = preprocess(conv, tokenizer, has_image=True)["input_ids"]
        if ids.dim() == 1:
            ids = ids.unsqueeze(0)
        # 정답(assistant) 부분을 잘라내어 생성 프롬프트만 남긴다.
        ids = ids.cuda()
        with torch.inference_mode():
            with torch.cuda.amp.autocast(dtype=torch.float16):
                out = model.generate(ids, uniad_pth=d["uniad_pth"], do_sample=False,
                                     temperature=0, max_new_tokens=256, num_beams=1)
        ans = tokenizer.batch_decode(out, skip_special_tokens=True)[0]
        if not _shown:
            _shown = True
            print("  --- 프롬프트 전문(형식 검증) ---", flush=True)
            for line in prompt.split("\n"): print("   |", line, flush=True)
            print("  --- 원문 응답 ---\n   |", repr(ans)[:300], flush=True)
            print("  ------------------------------", flush=True)
        traj = parse_traj(ans)
        tag = os.path.basename(f)
        if len(traj) >= 6:
            # ★nuScenes 규약: (횡, 전방) → 전방은 두 번째 성분
            lats = [p[0] for p in traj]; fwds = [p[1] for p in traj]
            xs, ys = fwds, lats          # xs=전방, ys=횡 (아래 판정용)
            mono = all(xs[i] <= xs[i + 1] + 1e-6 for i in range(len(xs) - 1))
            # ★ 축퇴(전부 0) 검출: 3초간 ego 가 실제로 이동한 거리와 비교.
            # spd(m/s) × 3s 의 최소 30% 는 전진해야 "의미 있는 예측"으로 본다.
            expected = spd * 3.0
            moved = xs[-1]
            degenerate = moved < max(0.5, expected * 0.3)
            good = mono and (not degenerate) and max(abs(y) for y in ys) < 5.0
            ok += good
            flag = "✅" if good else ("⚠️축퇴(제자리)" if degenerate else "⚠️")
            print(f"  {tag} spd={spd:4.1f} | x단조={mono} x_end={moved:6.2f} "
                  f"(기대~{expected:.1f}) |y|max={max(abs(y) for y in ys):5.2f} {flag}", flush=True)
            print(f"      traj={[(round(a,1),round(b,1)) for a,b in traj[:6]]}", flush=True)
        else:
            print(f"  {tag} ⚠️ 궤적 파싱 실패 | raw={ans[:120]!r}", flush=True)
    print(f"\n판정: {ok}/{len(picks)} 정상적인 전진 궤적", flush=True)


if __name__ == "__main__":
    main()
