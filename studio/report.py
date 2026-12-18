import sqlite3,json,pathlib,re,sys
c=sqlite3.connect("file:studio/runs.db?mode=ro",uri=True)
print("\n===== OCENKI (samo chisti krugove) =====")
q=("select r.topic,r.status,i.round,i.score_total,i.scores_json,i.blocking_json "
   "from runs r join iterations i on i.run_id=r.id where r.created_at>=? order by r.created_at,i.round")
n=0
for t,st,rd,tot,sc,bl in c.execute(q,(sys.argv[1],)):
    s=json.loads(sc) if sc else {}
    if not s: continue
    n+=1
    print("%-40s r%s tot=%-5s veo=%-4s callback=%-4s BLOCK=%s"%(
        t[:40],rd,tot,s.get("veo_feasible"),s.get("text_callback"),json.loads(bl) if bl else []))
if not n: print("(nyama zapisani ocenki - transportut e padnal vuv vsichki krugove)")
print("\n===== CHERNOVI: rutse / tela / gejt =====")
d=pathlib.Path.home()/"AppData/Local/hermes/content/writer"
for f in sorted(d.glob("*.md"),key=lambda x:x.stat().st_mtime)[-5:]:
    x=f.read_text(encoding="utf-8",errors="ignore")
    hits=re.findall(r"(?i)\bhand|\bfinger|\bpalm|\bhuman|\bperson|\bchild|\bbaby|\binfant",x)
    gate="DA" if "ГЕЙТ 2.5" in x else "NE"
    arc=re.search(r"arc:\s*(A\d+)",x)
    ug=re.search(r"ъгъл=([^\n·]+)",x)
    print("%-46s gejt=%-3s arc=%-4s rutse/tela=%-3d ugul=%s"%(
        f.name[:46],gate,arc.group(1) if arc else "?",len(hits),(ug.group(1).strip()[:28] if ug else "-")))
