"""UniAD가 내보내는 OpenDriveVLA용 텐서의 실제 shape를 덤프한다 (Step 2-0 2단계).
UniadAgent.run_step 을 감싸 결과 dict을 가로채 출력만 한다."""
import os, sys
os.environ['SOTIF_KEEP_UNIAD_FEATS'] = '1'   # 이식한 게이트 활성화

def install_probe():
    """UniAD 모델의 simple_test 결과를 가로채 shape 를 찍는다."""
    import uniad_b2d_agent as _ua
    orig_run_step = _ua.UniadAgent.run_step
    state = {'done': False}

    def probed(self, input_data, timestamp):
        out = orig_run_step(self, input_data, timestamp)
        if not state['done'] and hasattr(self, '_sotif_last_result'):
            state['done'] = True
        return out

    # 모델 forward 를 감싸서 결과 dict 을 직접 본다
    m = None
    def wrap_model(agent):
        nonlocal m
        m = agent.model
        orig_fwd = m.forward

        def fwd(*a, **kw):
            r = orig_fwd(*a, **kw)
            if not state['done']:
                state['done'] = True
                print("\n" + "="*70, flush=True)
                print("[DUMP] UniAD 출력 키/shape", flush=True)
                try:
                    d = r[0] if isinstance(r, (list, tuple)) else r
                    for k in ['track_query_embeddings', 'img_feat_2D', 'bev_embed',
                              'output_query_things', 'chosen_output_query_things']:
                        if k in d:
                            v = d[k]
                            s = tuple(v.shape) if hasattr(v, 'shape') else type(v).__name__
                            print(f"  ✅ {k:32s} {s}", flush=True)
                        else:
                            print(f"  ❌ {k:32s} 없음", flush=True)
                    print(f"  [전체 키] {sorted(d.keys())}", flush=True)
                except Exception as e:
                    print("  덤프 실패:", e, flush=True)
                print("="*70 + "\n", flush=True)
            return r
        m.forward = fwd
    return wrap_model

WRAP = install_probe()
