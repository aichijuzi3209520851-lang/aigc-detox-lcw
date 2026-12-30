#!/usr/bin/env python3
"""Explicit opt-in public benchmark retrieval; never called by the runtime Skill."""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parent
COMMITS={"HeraldofLight/C-ReD":"b90072cd218b6ebdbd1d1478ce6e439677f18192",
         "NLP2CT/NLPCC-2026-Task6-Detection":"961a485fa72f9821d6315836d46c9d94818b18b1"}

def fetch(root,source):
    repo=source["repo"];commit=source["commit"]
    if COMMITS.get(repo)!=commit:
        raise ValueError("unexpected source revision")
    rel=Path(source["local"].replace("\\","/"))
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("unexpected path")
    path=root/rel
    url="https://raw.githubusercontent.com/"+repo+"/"+commit+"/"+quote(source["source"])
    request=Request(url,headers={"User-Agent":"LCW-local-benchmark"})
    with urlopen(request,timeout=90) as stream:
        raw=stream.read(source["size"]+1)
    if len(raw)!=source["size"] or hashlib.sha256(raw).hexdigest()!=source["sha256"] or hashlib.sha1(
            b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=source["gitBlob"]:
        raise ValueError("benchmark content did not match pinned fingerprints")
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:
        f.write(raw)
    print(str(rel),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True,help="New local directory, approx. 78.5 MB")
    args=parser.parse_args()
    sources=json.loads((ROOT/"rc3-results.json").read_text("utf8"))["sources"]
    args.out.mkdir(parents=True,exist_ok=False)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda item:fetch(args.out,item),sources))
    with (args.out/"sources.json").open("x",encoding="utf8",newline="\n") as f:
        json.dump(sources,f,ensure_ascii=False,indent=2)
    print("Verified files:",len(sources))
if __name__=="__main__":
    main()
