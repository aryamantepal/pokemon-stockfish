import json, sys, statistics as st
rows=[json.loads(l) for l in open(sys.argv[1])]
rows=[r for r in rows if 'answer' in r]
n=len(rows)
def pct(xs,p):
    xs=sorted(xs); return xs[min(len(xs)-1,int(p*len(xs)))]
print("decisions", n)
from collections import Counter
print("answers", Counter(r['answer'] for r in rows))
print("depth2 rate %.1f%%" % (100*sum(r['answer']=='depth2' for r in rows)/n))
keys=['agent_ms','harness_ms','decide_ms','deepcopy_ms','from_poke_env_ms','heuristic','search_start_ms','opponent_view','replies','d1_ms','d1_done_ms','step_many','step_prep','step_wait','step_wait_first','step_build','build_clone','build_apply','build_link','send_dumps','send_loads','send_node_w0','send_node_w1','send_lockwait','evaluate','search_cpu_ms','search_end_ms','mewtwo_overlap_ms','pairs_n','step_many_n','evaluate_n','send_bytes_out','send_bytes_in']
print(f"{'key':22s} {'mean':>8s} {'p50':>8s} {'p90':>8s} {'p99':>8s} {'max':>8s}")
for k in keys:
    xs=[r.get(k) for r in rows if r.get(k) is not None]
    if not xs: continue
    print(f"{k:22s} {st.mean(xs):8.1f} {pct(xs,.5):8.1f} {pct(xs,.9):8.1f} {pct(xs,.99):8.1f} {max(xs):8.1f}")
