import sys, re
sys.stdout.reconfigure(encoding="utf-8")
def parse(fn):
    d={}; cur={}
    for line in open(fn,encoding="utf-8",errors="replace"):
        line=line.rstrip("\n")
        if line.startswith("Path = "):
            if cur.get("Path"): d[cur["Path"]]=cur
            cur={"Path":line[7:]}
        elif " = " in line and cur:
            k,v=line.split(" = ",1); cur[k]=v
    if cur.get("Path"): d[cur["Path"]]=cur
    return d
def norm(d):
    out={}
    for p,v in d.items():
        q=p.replace("\\","/")
        i=q.find("Lookhere.app/")
        if i<0: 
            out[q]=v; continue
        out[q[i:]]=v
    return out
a=norm(parse(sys.argv[1])); b=norm(parse(sys.argv[2]))
def size(v):
    try: return int(v.get("Size") or 0)
    except: return 0
onlya=sorted(set(a)-set(b)); onlyb=sorted(set(b)-set(a))
print("files rel",len(a),"ci",len(b)); print("only in REL",len(onlya),"only in CI",len(onlyb))
sa=sum(size(a[k]) for k in onlya); sb=sum(size(b[k]) for k in onlyb)
print("bytes only REL %.1f MB, only CI %.1f MB"%(sa/1e6,sb/1e6))
# group by top dirs
from collections import Counter
def grp(keys,d):
    c=Counter()
    for k in keys:
        parts=k.split("/")
        c["/".join(parts[:5])]+=size(d[k])
    return c
for name,keys,d in (("REL",onlya,a),("CI",onlyb,b)):
    print("--- only in",name)
    for k,v in grp(keys,d).most_common(25): print("%8.2f MB %s"%(v/1e6,k))
# size diffs on common
diff=[(size(b[k])-size(a[k]),k) for k in set(a)&set(b) if size(a[k])!=size(b[k])]
diff.sort()
print("--- common files size changed:",len(diff),"net %.1f MB"%(sum(x for x,_ in diff)/1e6))
for x,k in diff[:15]+diff[-15:]: print("%+10d %s"%(x,k))
for k in ["Lookhere.app/Contents/Info.plist"]:
    print(k, k in a, k in b)
