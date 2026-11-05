#!/usr/bin/env python
"""실행 전 환경 점검 (preflight).

CARLA 없이도 돌아가는 항목까지 먼저 확인하고, CARLA가 필요한 항목은 따로 표시한다.
    python check_env.py                 # 전체 점검
    python check_env.py --no-carla      # CARLA 관련 항목 건너뜀 (Windows 등)

종료 코드: 0 = 치명적 실패 없음, 1 = 치명적 실패 있음
"""
import argparse
import importlib
import os
import sys

# Windows 콘솔(cp949)에서 한글/기호가 깨지거나 UnicodeEncodeError 로 죽는 것을 막는다.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = os.path.dirname(os.path.abspath(__file__))
SV = os.path.join(ROOT, "sotif_validation")

OK, WARN, FAIL = "[ OK ]", "[WARN]", "[FAIL]"
_fatal = 0


def say(tag, msg, detail=""):
    global _fatal
    if tag is FAIL:
        _fatal += 1
    print("%s %s" % (tag, msg))
    if detail:
        for line in str(detail).strip().split("\n"):
            print("       %s" % line)


def check_python():
    v = sys.version_info
    s = "%d.%d.%d" % (v.major, v.minor, v.micro)
    if (v.major, v.minor) == (3, 8):
        say(OK, "Python %s (CARLA egg가 요구하는 cp38)" % s)
    else:
        say(WARN, "Python %s — CARLA egg는 3.8 전용이다" % s,
            "CARLA 런(main_runner/analyze_determinism)에는 conda env의 Python 3.8이 필요하다.\n"
            "report/gen_report.py 같은 CARLA 불필요 스크립트는 이 버전으로도 돌아간다.")


def check_layout():
    need = {
        "runner/main_runner.py": "런 실행 엔진",
        "runner/rss_supervisor.py": "RSS 안전감독자",
        "runner/analyze_determinism.py": "결정론 배치 분석",
        "agents/dummy_straight_agent.py": "더미 에이전트(외부 모델 불필요)",
        "agents/sotif.py": "환경 열화 토글",
        "scenarios/lead_brake.py": "pair1 앞차급제동",
        "scenarios/cut_in.py": "pair2 끼어들기",
        "scenarios/__init__.py": "scenarios 패키지 마커",
        "configs/pair1_intervention.yaml": "실험 설정 예시",
        "report/gen_report.py": "리포트 재생성(CARLA 불필요)",
    }
    missing = [p for p in need if not os.path.exists(os.path.join(SV, p))]
    if missing:
        say(FAIL, "디렉토리 레이아웃 불완전", "없는 파일:\n" + "\n".join("  " + m for m in missing))
    else:
        say(OK, "디렉토리 레이아웃 정상 (%d개 핵심 파일 확인)" % len(need))

    for d in ("logs", "media/sotif", "report/tables", "report/figures"):
        p = os.path.join(SV, d)
        if not os.path.isdir(p):
            os.makedirs(p)
            say(WARN, "출력 디렉토리 생성: sotif_validation/%s" % d,
                "gen_report.py 등은 디렉토리를 자동 생성하지 않는다.")


def check_pkgs(skip_carla):
    # CARLA 런을 할 때만 치명적이다. --no-carla 모드(리포트 재생성 등)에서는 경고로 낮춘다.
    for mod, why, needed_for_run in [
        ("yaml", "설정 파일 로드 (pyyaml)", True),
        ("numpy", "러너 수치 계산", True),
        ("cv2", "환경 열화 이미지 처리 (opencv-python), sotif.py", False),
    ]:
        try:
            m = importlib.import_module(mod)
            say(OK, "%s %s - %s" % (mod, getattr(m, "__version__", ""), why))
        except Exception as e:
            tag = FAIL if (needed_for_run and not skip_carla) else WARN
            extra = "" if not skip_carla else "\n(--no-carla 모드라 경고로 낮춤. CARLA 런에는 필수다.)"
            say(tag, "%s import 실패 - %s" % (mod, why), "%s%s" % (e, extra))

    if skip_carla:
        say(WARN, "carla 점검 건너뜀 (--no-carla)")
        return
    try:
        import carla
    except Exception as e:
        say(FAIL, "carla import 실패", "%s\n\nPYTHONPATH에 RSS 내장 egg를 넣어야 한다:\n"
            "  export PYTHONPATH=<carla-src>/PythonAPI/carla/dist/"
            "carla-0.9.15-py3.8-linux-x86_64.egg\n"
            "빌드법: docs/BUILD_RSS.md" % e)
        return
    say(OK, "carla import 성공 (%s)" % getattr(carla, "__file__", "?"))
    rss = [n for n in ("RssSensor", "RssRestrictor") if hasattr(carla, n)]
    if len(rss) == 2:
        say(OK, "RSS 클래스 존재 — RssSensor, RssRestrictor")
    else:
        say(FAIL, "RSS 클래스 없음 (찾은 것: %s)" % (rss or "없음"),
            "pip로 받은 carla 휠에는 RSS가 없다. ad-rss-lib를 켜고 직접 빌드한 egg가 필요하다.\n"
            "docs/BUILD_RSS.md 참고. --rss 플래그를 쓰는 모든 런이 이 egg 없이는 불가능하다.")


def check_configs():
    try:
        import yaml
    except Exception:
        say(WARN, "설정 파일 점검 건너뜀 (pyyaml 없음)")
        return
    cdir = os.path.join(SV, "configs")
    if not os.path.isdir(cdir):
        say(FAIL, "configs/ 디렉토리 없음")
        return
    bad = []
    classes = set()
    for fn in sorted(os.listdir(cdir)):
        if not fn.endswith(".yaml"):
            continue
        try:
            with open(os.path.join(cdir, fn), encoding="utf-8") as fh:
                d = yaml.safe_load(fh)
            for k in ("name", "scenario_class", "common"):
                if k not in d:
                    raise KeyError(k)
            classes.add(d["scenario_class"])
        except Exception as e:
            bad.append("%s: %s" % (fn, e))
    if bad:
        say(FAIL, "설정 파일 파싱 실패", "\n".join(bad))
    else:
        say(OK, "설정 YAML %d개 파싱 정상"
            % len([f for f in os.listdir(cdir) if f.endswith(".yaml")]))

    # scenario_class 닷 경로가 실제로 import 되는지 (carla 필요 — 실패해도 경고)
    sys.path.insert(0, SV)
    for dotted in sorted(classes):
        mod, cls = dotted.rsplit(".", 1)
        try:
            got = getattr(importlib.import_module(mod), cls)
            say(OK, "scenario_class import 성공 — %s" % dotted)
        except Exception as e:
            say(WARN, "scenario_class import 실패 — %s" % dotted,
                "%s: %s\n(carla 미설치면 정상적인 실패다)" % (type(e).__name__, e))


def check_server(port):
    try:
        import carla
    except Exception:
        say(WARN, "CARLA 서버 점검 건너뜀 (carla 모듈 없음)")
        return
    try:
        c = carla.Client("localhost", port)
        c.set_timeout(5.0)
        say(OK, "CARLA 서버 응답 — 버전 %s (port %d)" % (c.get_server_version(), port))
    except Exception as e:
        say(WARN, "CARLA 서버 연결 실패 (port %d)" % port,
            "%s\n서버를 먼저 띄운다:\n"
            "  cd <carla0915> && ./CarlaUE4.sh -carla-rpc-port=%d "
            "-RenderOffScreen -quality-level=Low &" % (e, port))


def check_report_inputs():
    logs = os.path.join(SV, "logs")
    bases = ["pair1_lead_brake_intervention.rss", "pair1_lead_brake_baseline.rss",
             "pair2_cut_in_intervention.rss", "pair2_cut_in_baseline.rss",
             "pair1_lead_brake_intervention.rss.fault50",
             "pair2_cut_in_intervention.rss.fault50",
             "pair1_lead_brake_intervention.rss.nolatch"]
    missing = [f for b in bases for r in (0, 1, 2)
               for f in ("%s.r%d.log" % (b, r), "%s.r%d.events.jsonl" % (b, r))
               if not os.path.exists(os.path.join(logs, f))]
    if missing:
        say(WARN, "gen_report.py 입력 로그 %d개 누락" % len(missing),
            "\n".join("  " + m for m in missing[:6]) +
            ("\n  ... 외 %d개" % (len(missing) - 6) if len(missing) > 6 else ""))
    else:
        say(OK, "gen_report.py 입력 로그 42개 모두 존재 — CARLA 없이 바로 실행 가능",
            "실행: cd sotif_validation && python report/gen_report.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-carla", action="store_true", help="CARLA 관련 점검 생략")
    ap.add_argument("--port", type=int, default=int(os.environ.get("CARLA_PORT", 2000)))
    a = ap.parse_args()

    print("=" * 68)
    print(" SOTIF/VLA 하네스 환경 점검   ROOT=%s" % ROOT)
    print("=" * 68)
    for title, fn in [
        ("1. Python", lambda: check_python()),
        ("2. 디렉토리 레이아웃", lambda: check_layout()),
        ("3. 의존 패키지", lambda: check_pkgs(a.no_carla)),
        ("4. 실험 설정", lambda: check_configs()),
        ("5. CARLA 서버", lambda: None if a.no_carla else check_server(a.port)),
        ("6. 리포트 재생성 입력", lambda: check_report_inputs()),
    ]:
        print("\n--- %s ---" % title)
        fn()

    print("\n" + "=" * 68)
    if _fatal:
        print(" 치명적 실패 %d건 — 위 [FAIL] 항목을 먼저 해결해야 한다." % _fatal)
    else:
        print(" 치명적 실패 없음. [WARN] 항목은 하려는 작업에 따라 선택적이다.")
    print("=" * 68)
    return 1 if _fatal else 0


if __name__ == "__main__":
    sys.exit(main())
