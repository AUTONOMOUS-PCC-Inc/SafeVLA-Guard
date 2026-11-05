"""OpenDriveVLA 추론 서버 (프로세스 B) — 파일 브리지 방식.

왜 별도 프로세스인가:
  UniAD(Bench2DriveZoo)는 torch 2.4 로 컴파일된 CUDA 확장(`mmcv/_ext.so`)을 쓰고,
  OpenDriveVLA 는 torch 2.1.2 + mmcv-full 1.7.2 를 쓴다. 한 env 에 넣으면
  `undefined symbol: _ZNK3c105Error4whatEv` 로 깨진다(실측 확인).
  → 프로세스를 분리하고 파일로 주고받는다. CARLA sync 모드라 대기 중 시뮬 시간이
    멈추므로 실시간성 손해가 없다.

프로토콜 (bridge_dir 안에서):
  {tick:05d}.req.pth   ← A가 기록: {"uniad_pth":…, "ego_hist":[…], "mission":…}
  {tick:05d}.resp.json ← B가 기록: {"traj": [[lat,fwd] × 6], "raw": "<원문>"}
  STOP                 ← A가 종료 시 생성하면 서버도 종료

좌표 규약(실험으로 확정): 프롬프트/출력 모두 **(횡, 전방)** 순서.
  전방을 첫 성분에 넣으면 모델이 (0,0) 축퇴 출력을 냄.

실행: odvla env 에서
  python odvla_server.py --bridge-dir /tmp/odvla_bridge
"""
import argparse
import json
import os
import sys
import time

ODVLA_ROOT = "/home/ubuntu/OpenDriveVLA"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bridge-dir", required=True)
    ap.add_argument("--ckpt", default=ODVLA_ROOT + "/checkpoints/OpenDriveVLA-0.5B")
    ap.add_argument("--timeout", type=float, default=1800.0, help="요청 없을 때 종료까지 대기(초)")
    args = ap.parse_args()

    sys.path.insert(0, ODVLA_ROOT)
    sys.path.insert(0, "/home/ubuntu/simlingo/sotif_validation")
    os.chdir(ODVLA_ROOT)
    os.makedirs(args.bridge_dir, exist_ok=True)

    import torch
    from llava.model.builder import load_pretrained_model
    from llava.train.train import preprocess
    from probe_odvla import build_prompt, parse_traj   # 검증된 프롬프트 생성/파싱 재사용

    print(f"[odvla-server] 모델 로드: {args.ckpt}", flush=True)
    # attn_implementation="eager": flash_attn 미설치 환경 대응(기본값이 flash_attention_2).
    tokenizer, model, _, _ = load_pretrained_model(
        args.ckpt, None, "llava_qwen", device_map="cuda", attn_implementation="eager")
    model.eval()
    print("[odvla-server] READY", flush=True)
    # A 프로세스가 서버 준비를 감지할 수 있도록 마커 파일 생성
    with open(os.path.join(args.bridge_dir, "READY"), "w") as f:
        f.write("1")

    last_seen = time.time()
    done = set()
    while True:
        if os.path.exists(os.path.join(args.bridge_dir, "STOP")):
            print("[odvla-server] STOP 감지, 종료", flush=True)
            break
        reqs = sorted(p for p in os.listdir(args.bridge_dir) if p.endswith(".req.pth"))
        reqs = [r for r in reqs if r not in done]
        if not reqs:
            if time.time() - last_seen > args.timeout:
                print("[odvla-server] 타임아웃, 종료", flush=True)
                break
            time.sleep(0.01)
            continue

        for r in reqs:
            path = os.path.join(args.bridge_dir, r)
            try:
                d = torch.load(path, map_location="cuda")
            except Exception:
                time.sleep(0.02)          # 기록 도중일 수 있으니 다음 루프에 재시도
                continue
            done.add(r)
            last_seen = time.time()

            prompt, _his, _spd = build_prompt(d["ego_hist"], d.get("mission", "keep forward"))
            conv = [[{"from": "human", "value": prompt}, {"from": "gpt", "value": ""}]]
            ids = preprocess(conv, tokenizer, has_image=True)["input_ids"]
            if ids.dim() == 1:
                ids = ids.unsqueeze(0)
            with torch.inference_mode():
                with torch.cuda.amp.autocast(dtype=torch.float16):
                    out = model.generate(ids.cuda(), uniad_pth=d["uniad_pth"],
                                         do_sample=False, temperature=0,
                                         max_new_tokens=128, num_beams=1)
            ans = tokenizer.batch_decode(out, skip_special_tokens=True)[0]
            traj = parse_traj(ans)[:6]            # [(lat, fwd) × 6]

            resp = os.path.join(args.bridge_dir, r.replace(".req.pth", ".resp.json"))
            tmp = resp + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"traj": traj, "raw": ans[:200]}, f)
            os.replace(tmp, resp)                  # 원자적 교체(부분 읽기 방지)
            try:
                os.remove(path)                    # 처리한 요청 정리
            except OSError:
                pass


if __name__ == "__main__":
    main()
