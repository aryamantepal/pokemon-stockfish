import time,numpy as np
from pathlib import Path
from agents.tinypolicy.data import load_examples, Examples
from agents.tinypolicy.encoder import Encoder
from agents.tinypolicy.vocab import Vocabs, VOCAB_PATH
D="data/decisions/"
t=time.time()
ex,c=load_examples([D+"arceus-mewtwo",D+"mewtwo-alakazam2",D+"mewtwo-rampardos",D+"arceus-alakazam"],Encoder(Vocabs.load(Path(VOCAB_PATH))),
  agents=["SearchBot-v1","Arceus"],drop_fallbacks={D+"arceus-mewtwo":D+"arceus-mewtwo.results.jsonl",D+"mewtwo-alakazam2":D+"mewtwo-alakazam2.results.jsonl",D+"mewtwo-rampardos":D+"mewtwo-rampardos.results.jsonl",D+"arceus-alakazam":D+"arceus-alakazam.results.jsonl"})
print(c,time.time()-t)
ex.save(D+"new-0612.npz")
old=Examples.load(D+"mewtwo-v3.npz")
print(len(old), set(old.agent))
import collections
print(collections.Counter(ex.agent))
def cat(a,b):
    return Examples(np.concatenate([a.x,b.x]),np.concatenate([a.slot,b.slot]),np.concatenate([a.value,b.value]),np.concatenate([a.n_legal,b.n_legal]),a.battle+b.battle,a.agent+b.agent,np.concatenate([a.turn,b.turn]),np.concatenate([a.length,b.length]))
m=[i for i,a in enumerate(ex.agent) if a=="SearchBot-v1"]
A=cat(old,ex.subset(m)); B=cat(old,ex)
print(len(A),len(B),len(set(A.battle)),len(set(B.battle)))
A.save(D+"more-A.npz"); B.save(D+"more-B.npz")
