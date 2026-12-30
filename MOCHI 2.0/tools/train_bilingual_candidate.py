"""Train a tiny randomly initialized bilingual candidate, held out by semantic combination."""
import argparse, hashlib, json, random, time
from pathlib import Path
import torch
from torch import nn
from mochi_model.bilingual import authored_pairs

def data():
    train, test = [], []
    for key,en,la in authored_pairs():
        target = test if int(hashlib.sha256(repr(key).encode()).hexdigest(),16)%5==0 else train
        target.extend([("en-la "+en,la),("la-en "+la,en)])
    return train,test

class Candidate(nn.Module):
    def __init__(self,n):
        super().__init__()
        self.emb=nn.Embedding(n,32,padding_idx=0)
        self.enc=nn.GRU(32,64,batch_first=True)
        self.dec=nn.GRU(32,64,batch_first=True)
        self.out=nn.Linear(64,n)
    def forward(self,x,y):
        _,h=self.enc(self.emb(x))
        z,_=self.dec(self.emb(y),h)
        return self.out(z)
    def generate(self,x,limit=9):
        _,h=self.enc(self.emb(x))
        token=torch.full((len(x),1),1,dtype=torch.long)
        preds=[]
        for _ in range(limit):
            z,h=self.dec(self.emb(token),h)
            token=self.out(z).argmax(-1)
            preds.append(token)
        return torch.cat(preds,1)

def main():
    p=argparse.ArgumentParser(); p.add_argument("--epochs",type=int,default=30); p.add_argument("--output",type=Path,required=True); p.add_argument("--report",type=Path,required=True); args=p.parse_args()
    torch.manual_seed(84); torch.set_num_threads(2); random.seed(84)
    train,test=data(); vocab=["<pad>","<bos>","<eos>","<unk>"]+sorted({w for pair in train for text in pair for w in text.split()})
    ids={w:i for i,w in enumerate(vocab)}
    def encode(s,bos=False):
        n=([1] if bos else [])+[ids.get(w,3) for w in s.split()]+[2]
        return n+[0]*(9-len(n))
    def batch(pairs):
        return torch.tensor([encode(x) for x,_ in pairs]),torch.tensor([encode(y,True) for _,y in pairs])
    xt,yt=batch(train); xv,yv=batch(test)
    model=Candidate(len(vocab)); opt=torch.optim.AdamW(model.parameters(),lr=.004)
    lossfn=nn.CrossEntropyLoss(ignore_index=0)
    for epoch in range(args.epochs):
        model.train()
        for idx in torch.randperm(len(train)).split(128):
            x,y=xt[idx],yt[idx]; out=model(x,y[:,:-1])
            loss=lossfn(out.reshape(-1,len(vocab)),y[:,1:].reshape(-1)); opt.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.0);opt.step()
        if epoch%5==4: print(epoch+1,round(loss.item(),4),flush=True)
    model.eval()
    with torch.no_grad():
        pred=model.generate(xv)
    def trim(row):
        row=row.tolist()
        return row[:row.index(2)] if 2 in row else row
    stats={}
    for direction in ("en-la","la-en"):
        indices=[i for i,(x,_) in enumerate(test) if x.startswith(direction+" ")]
        correct=sum(trim(pred[i])==trim(yv[i,1:]) for i in indices)
        tokens=sum(len(trim(yv[i,1:])) for i in indices)
        good=sum(sum(a==b for a,b in zip(trim(pred[i]),trim(yv[i,1:]))) for i in indices)
        stats[direction]={"exact":correct,"total":len(indices),"token_accuracy":good/tokens}
    report={"train_pairs":len(train),"heldout_pairs":len(test),"parameters":sum(p.numel() for p in model.parameters()),"epochs":args.epochs,"raw_heldout":stats,"split":"SHA256 of semantic triple, both directions and all number forms grouped","promotion":False,"scope":"controlled grammar only; no external weights or corpus"}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    torch.save({"state":model.state_dict(),"vocab":vocab,"report":report},args.output)
    args.report.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__": main()
