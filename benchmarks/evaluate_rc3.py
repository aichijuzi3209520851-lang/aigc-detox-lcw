#!/usr/bin/env python3
"""External writing-style audit. No training, no threshold search, no per-text output."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import time
from collections import Counter, defaultdict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
from aigc_detox_lcw_scan import build_chunks, chunk_to_dict, count_chars, normalize_paragraphs, VERSION
from lcw_scoring import CONFIG, score_chunks, language_info

BASELINE = "782805bd9805ed57eda22e5c6d0ab41833132f9a"
SEED = "LCW-external-audit-20261230-v1"
THRESHOLDS = (0.30, 0.65)
DOMAINS = {"composition", "film review", "news", "paper", "question answer"}
GENERATORS = {"human", "deepseek-r1", "gpt-4o", "qwen-2.5"}
REVISIONS = {"HeraldofLight/C-ReD":"b90072cd218b6ebdbd1d1478ce6e439677f18192",
             "NLP2CT/NLPCC-2026-Task6-Detection":"961a485fa72f9821d6315836d46c9d94818b18b1"}

def fingerprint(text):
    return hashlib.sha256("".join(text.split()).encode("utf8")).hexdigest()

def sort_key(row, domain, generator):
    return hashlib.sha256(f"{SEED}|{domain}|{generator}|{row['id']}".encode()).digest()

def document_score(text):
    chunks = [chunk_to_dict(c) for c in build_chunks(text)]
    available = sum(count_chars(p) for p in normalize_paragraphs(text))
    included = sum(c["charCount"] for c in chunks)
    if not included:
        return None, 0.0, "unscored"
    scores = score_chunks(chunks)
    value = round(sum(c["charCount"]*r["styleScore"] for c,r in zip(chunks,scores,strict=True))/included,6)
    return value, included/available, language_info(" ".join(c["text"] for c in chunks))["lengthStatus"]

def wilson(success, total):
    if not total:
        return None
    p=success/total;z=1.95996398454
    center=(p+z*z/(2*total))/(1+z*z/total)
    radius=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/(1+z*z/total)
    return [round(max(0.,center-radius),6),round(min(1.,center+radius),6)]

def auc(pos, neg):
    if not pos or not neg:
        return None
    data=sorted([(s,1) for s in pos]+[(s,0) for s in neg])
    rank_sum=0.;i=0
    while i<len(data):
        j=i+1
        while j<len(data) and data[j][0]==data[i][0]:
            j+=1
        rank_sum+=(i+1+j)/2*sum(x[1] for x in data[i:j])
        i=j
    return round((rank_sum-len(pos)*(len(pos)+1)/2)/(len(pos)*len(neg)),6)

def describe(rows):
    all_scores=[r["score"] for r in rows if r["score"] is not None]
    result={"n":len(rows),"scored":len(all_scores),"unscored":len(rows)-len(all_scores),
            "scoreMedian":round(statistics.median(all_scores),6) if all_scores else None,
            "scoreMean":round(statistics.mean(all_scores),6) if all_scores else None,
            "meanCharacterCoverage":round(statistics.mean(r["coverage"] for r in rows),6) if rows else None,
            "lengthStatus":dict(Counter(r["lengthStatus"] for r in rows))}
    result["thresholds"]={}
    for t in THRESHOLDS:
        k=sum(s>=t for s in all_scores)
        result["thresholds"][str(t)]={"flagged":k,"rate":round(k/len(all_scores),6) if all_scores else None,
                                     "wilson95":wilson(k,len(all_scores))}
    return result

def binary(rows):
    human=[r for r in rows if r["label"]=="human"]
    gen=[r for r in rows if r["label"]=="generated"]
    y=describe(human);z=describe(gen)
    out={"human":y,"generated":z,"auroc":auc([r["score"] for r in gen if r["score"] is not None],
                                               [r["score"] for r in human if r["score"] is not None]),
         "thresholds":{}}
    for t in THRESHOLDS:
        h=y["thresholds"][str(t)];g=z["thresholds"][str(t)]
        fp, tp=h["flagged"],g["flagged"]
        tn, fn=y["scored"]-fp,z["scored"]-tp
        fpr=h["rate"];tpr=g["rate"]
        f1=2*tp/(2*tp+fp+fn) if (2*tp+fp+fn) else None
        out["thresholds"][str(t)]={"tp":tp,"tn":tn,"fp":fp,"fn":fn,"fpr":fpr,"tpr":tpr,
            "fnr":round(1-tpr,6) if tpr is not None else None,
            "balancedAccuracy":round((1-fpr+tpr)/2,6) if fpr is not None and tpr is not None else None,
            "positiveF1":round(f1,6) if f1 is not None else None,"fpr95":h["wilson95"],"tpr95":g["wilson95"]}
    return out

def load_sources(directory):
    manifest=json.loads((directory/"sources.json").read_text("utf8"))
    expected={(d,g) for d in DOMAINS for g in GENERATORS}
    seen=set(); records=[]; contest={}
    for source in manifest:
        repo=source["repo"]
        if source["commit"]!=REVISIONS[repo]:
            raise ValueError("unexpected benchmark revision")
        rel=Path(source["local"].replace("\\","/"))
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("unexpected relative path")
        raw=(directory/rel).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=source["sha256"] or hashlib.sha1(
                b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=source["gitBlob"]:
            raise ValueError("source hash differs from manifest")
        if repo.endswith("C-ReD"):
            domain=rel.parent.name
            generator=rel.stem.split("_")[-1]
            if (domain,generator) not in expected or (domain,generator) in seen:
                raise ValueError("unexpected/duplicate domain-generator file")
            seen.add((domain,generator))
            import io
            rows=list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"),newline="")))
            if len(rows)!=source["rows"] or len({r["id"] for r in rows})!=len(rows):
                raise ValueError("row count or ID mismatch")
            if any(r["label"]!=("1" if generator=="human" else "0") for r in rows):
                raise ValueError("C-ReD labels differ from official file groups")
            # Paper: every row. Other domains: fixed limit by metadata hash before any score.
            chosen=sorted(rows,key=lambda r:sort_key(r,domain,generator))
            if domain!="paper":
                chosen=chosen[:250]
            records.extend({"benchmark":"C-ReD","domain":domain,"generator":generator,
                            "category":r.get("category",""),"text":r["text"],
                            "label":"human" if generator=="human" else "generated",
                            "sourceGroup":str(r.get("original_id") or r["id"])} for r in chosen)
        else:
            contest[rel.name]=json.loads(raw)
    if seen!=expected or set(contest)!={"testp2.json","testp2_testing_label.json"}:
        raise ValueError("missing source files")
    hidden={str(r["id"]):r["text"] for r in contest["testp2.json"]}
    labeled=contest["testp2_testing_label.json"]
    if len(hidden)!=len(labeled) or len({str(r["id"]) for r in labeled})!=len(labeled):
        raise ValueError("Phase 2 ID mismatch")
    if any(hidden.get(str(r["id"]))!=r["text"] for r in labeled):
        raise ValueError("official test text differs from labeled file")
    for r in labeled:
        label={"0":"human","1":"generated","2":"refined"}[str(r["label"])]
        records.append({"benchmark":"NLPCC-2026-P2","domain":"all","generator":"unknown",
                        "category":"","text":r["text"],"label":label,"sourceGroup":str(r["id"])})
    # Count repeated text explicitly; no label-conditioned removal or tuning.
    hashes=defaultdict(list)
    for r in records:
        hashes[fingerprint(r["text"])].append(r)
    overlaps={"uniqueNormalizedTexts":len(hashes),"repeatedRows":len(records)-len(hashes),
              "conflictingLabelGroups":sum(len({r["label"] for r in group})>1 for group in hashes.values()),
              "crossBenchmarkGroups":sum(len({r["benchmark"] for r in group})>1 for group in hashes.values())}
    return records,manifest,overlaps

def evaluate(directory):
    start=time.perf_counter()
    if VERSION not in {"1.0.0-public-rc3","1.0.0-public-rc4","1.0.0-public-rc5","1.0.0-public-rc6"} or (CONFIG["medium"],CONFIG["high"])!=THRESHOLDS:
        raise ValueError("this release audit is fixed to rc3's declared thresholds")
    records,manifest,overlaps=load_sources(directory)
    for i,r in enumerate(records,1):
        score,coverage,status=document_score(r.pop("text"))
        r.update(score=score,coverage=coverage,lengthStatus=status)
        if i%500==0:
            print(f"{i}/{len(records)} scored",file=sys.stderr,flush=True)
    cred=[r for r in records if r["benchmark"]=="C-ReD"]
    task=[r for r in records if r["benchmark"]=="NLPCC-2026-P2"]
    per_domain={d:binary([r for r in cred if r["domain"]==d]) for d in sorted(DOMAINS)}
    paper=[r for r in cred if r["domain"]=="paper"]
    result={"schemaVersion":1,"projectVersion":VERSION,"baselineCommit":BASELINE,"seed":SEED,
            "thresholds":list(THRESHOLDS),"selectedRows":len(records),"overlaps":overlaps,
            "selection":"C-ReD academic all rows, 250 per other domain/generator via fixed ID hash; NLPCC all labeled Phase 2 rows",
            "sources":manifest,"elapsedSeconds":round(time.perf_counter()-start,3),
            "cred":{"all":binary(cred),"domains":per_domain,
                    "paperCategories":{name:binary([r for r in paper if r["category"]==name]) for name in ("abstract","introduction")},
                    "paperGenerators":{g:binary([r for r in paper if r["generator"] in {"human",g}]) for g in sorted(GENERATORS-{"human"})},
                    "paperLengthStatus":{s:binary([r for r in paper if r["lengthStatus"]==s]) for s in sorted({r["lengthStatus"] for r in paper})}},
            "nlpcc":{"pureBinary":binary(task),"refined":describe([r for r in task if r["label"]=="refined"]),
                      "allClasses":{label:describe([r for r in task if r["label"]==label]) for label in ("human","generated","refined")}},
            "limitations":["Source labels, not verified individual author identities. No external platform scores.",
                "No edits or model training. No threshold calibration. AUC uses scorable texts; no-score reported separately.",
                "C-ReD sampling by fixed IDs, not representative of real-world prevalence. Repeated and related prompts reduce effective independence.",
                "Wilson intervals are descriptive row-level intervals; correlated source groups may widen real uncertainty.",
                "No claim of complete disjointness from all prior public corpora or generalizability to full student theses."]}
    return result

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("dataset_dir",type=Path)
    cli.add_argument("--out",type=Path,required=True)
    args=cli.parse_args(argv)
    if args.out.exists():
        cli.error("result path already exists")
    result=evaluate(args.dataset_dir)
    with args.out.open("x",encoding="utf8",newline="\n") as f:
        json.dump(result,f,ensure_ascii=False,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps({"selectedRows":result["selectedRows"],"overlaps":result["overlaps"],
                      "elapsedSeconds":result["elapsedSeconds"],"result":str(args.out)},ensure_ascii=False))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
