import json,pathlib,shutil
p=pathlib.Path("rubrics.json"); shutil.copy(p,"rubrics.pre-2.5.json")
d=json.loads(p.read_text(encoding="utf-8"))
v=d["domains"]["video"] if "domains" in d else d["video"]
v["max_rounds"]=3
s=v.get("system_prompt_suffix","")
old="Регистърът на рисковете от 5.2 се прилага буквално."
new=("Гейтът от Стъпка 2.5 се прилага буквално и ПРЕДИ избора на arc. "
     "Редът 🚦 ГЕЙТ 2.5 е задължителен в изхода. Ръка, дете или второ живо тяло "
     "в промпт означава пропуснат гейт, не лош промпт.")
if old in s: v["system_prompt_suffix"]=s.replace(old,new); print("suffix: OK")
elif "ГЕЙТ 2.5" in s: print("suffix: veche e patchnat")
else: v["system_prompt_suffix"]=s+"\n\n"+new; print("suffix: dobaven nakraya")
p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding="utf-8")
print("max_rounds: 3")
