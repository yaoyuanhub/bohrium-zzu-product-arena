"""Compare library identities with deposited Crossref records. Internet retrieval is explicit."""
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from time import monotonic
from urllib.error import HTTPError,URLError
from urllib.parse import quote
from urllib.request import urlopen,Request
from xml.etree.ElementTree import ParseError
from evidence import digest,read,save
from identity import conflicts
from library import records,doi

def check(items,aliases,documents,receipts,online,limit,work):
    known={}
    hashes={}
    for receipt in receipts:
        path=receipt.resolve()
        value=json.loads(read(path))
        if not isinstance(value,dict) or "message" not in value or value.get("status")!="ok":
            raise ValueError("expected a complete Crossref JSON response: "+str(path))
        hashes[str(path)]=digest(path)
        for _,r in records(read(path),"json"):
            if r.get("DOI"):
                known.setdefault(doi(r["DOI"]),[]).append((r,str(path)))
    seen=0
    stop=monotonic()+45
    result=[]
    for key,item in items.items():
        if aliases[key]!=key:
            continue
        identifier=doi(item.get("DOI",""))
        doc=[d["source"] for d in documents if d["binding"]==key]
        row=dict(record=key,DOI=identifier,original_documents=doc,
                 status="original-header-match" if doc else "library-only")
        result.append(row)
        if not identifier:
            continue
        if not re.fullmatch(r"10\.\d+(?:\.\d+)*/\S+",identifier):
            row.update(status="identifier-review",reason="Unrecognized DOI shape. Inspect the original identifier.")
            continue
        if identifier not in known and online:
            if seen>=limit or monotonic()>=stop:
                row.update(status="lookup-deferred",reason="Lookup budget reached. Local evidence remains available.")
                continue
            url="https://api.crossref.org/works/"+quote(identifier,safe="/")
            seen+=1
            try:
                req=Request(url,headers={"User-Agent":"citation-sync/4.0 (scholarly reference checking)","Accept":"application/json"})
                with urlopen(req,timeout=max(.5,min(6,stop-monotonic()))) as reply:
                    raw=reply.read(8000001)
                if len(raw)>8000000:
                    raise ValueError("registry response exceeds size budget")
                data=json.loads(raw)
                if data.get("status")!="ok" or not isinstance(data.get("message"),dict):
                    raise ValueError("unexpected registry response")
                _,r=next(records(raw.decode("utf-8"),"json"))
                path=work/"registry"/(sha256(identifier.encode()).hexdigest()+".json")
                save(path,data)
                hashes[str(path)]=digest(path)
                known[identifier]=[(r,str(path))]
                row.update(url=url,retrieved_utc=datetime.now(timezone.utc).isoformat())
            except (OSError,HTTPError,URLError,ValueError,StopIteration,ParseError) as exc:
                row.update(status="lookup-unconfirmed",reason=str(exc))
                continue
        if identifier in known:
            evidence=[]
            for record,path in known[identifier]:
                fields=conflicts(item,record)
                evidence.append(dict(receipt=path,sha256=hashes[path],title=record.get("title"),conflicting_fields=fields))
            mismatch=any(e["conflicting_fields"] for e in evidence)
            titled=item.get("title") and all(e["title"] for e in evidence)
            row.update(status="metadata-conflict" if mismatch else "registry-matched" if titled else "metadata-incomplete",
                       receipts=evidence)
    return result,hashes

