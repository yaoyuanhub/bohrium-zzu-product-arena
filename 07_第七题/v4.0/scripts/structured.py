"""Select one field under conditions evaluated on the same CSV/TSV row or JSON object."""
import csv
import json

def esc(k):
    return str(k).replace("~","~0").replace("/","~1")

def display(v):
    return v if isinstance(v,str) else json.dumps(v,ensure_ascii=False,separators=(",",":"))

def cards(path):
    def row(location,fields):
        quote="\n".join(f"{k} = {display(d['value'])}" for k,d in fields.items())
        return dict(kind="structured",page=None,quote=quote,location=location,fields=fields)
    if path.suffix.lower() in (".tsv",".csv"):
        with path.open(encoding="utf-8-sig",newline="") as fh:
            reader=csv.reader(fh,delimiter="\t" if path.suffix.lower()==".tsv" else ",")
            names=next(reader,[])
            if not names or len(set(names))!=len(names) or any(not n.strip() for n in names):
                raise ValueError("structured source requires distinct nonempty column headers")
            for n,values in enumerate(reader,2):
                if not values: continue
                if len(values)!=len(names): raise ValueError("wrong column count at row "+str(n))
                yield row(f"row {n}",{k:dict(value=v,locator=f"R{n}C{c}",header=k) for c,(k,v) in enumerate(zip(names,values),1)})
    else:
        def walk(x,p,parents):
            if isinstance(x,list):
                for n,v in enumerate(x): yield from walk(v,p+"/"+str(n),parents)
            elif isinstance(x,dict):
                local={k:dict(value=v,locator=p+"/"+esc(k)) for k,v in x.items() if v is not None and not isinstance(v,(dict,list))}
                fields={**parents,**local}
                if local: yield row(p or "(root)",fields)
                for k,v in x.items():
                    if isinstance(v,(list,dict)): yield from walk(v,p+"/"+esc(k),fields)
        def unique(kv):
            if len(dict(kv))!=len(kv): raise ValueError("duplicate JSON object key")
            return dict(kv)
        yield from walk(json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=unique),"",{})

def select(card,field,where):
    fields=card.get("fields",{})
    if field not in fields or not isinstance(where,dict) or any(k not in fields or fields[k]["value"]!=v for k,v in where.items()):
        raise ValueError("field and conditions must all match this one source record")
    entry=fields[field]
    return dict(record=card["location"],field=field,locator=entry["locator"],value=entry["value"],where=where,
                condition_locations={k:fields[k]["locator"] for k in where})
