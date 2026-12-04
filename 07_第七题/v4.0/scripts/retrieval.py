"""Local evidence retrieval over manuscript clauses, contextual paragraphs and table cards."""
from collections import Counter,defaultdict
from math import log
import hashlib
import re
import unicodedata
from triage import HEADING,CITATION,EMPIRICAL,quantities

BASE_ALIASES={
    "样本量":"sample size participants", "误差":"error uncertainty", "错误率":"error rate",
    "下降":"decrease reduction lower", "上升":"increase higher", "比例":"proportion percent",
    "训练":"training", "基线":"baseline", "每块":"per", "图像":"images", "批量":"batch size",
    "表格":"table", "表中":"table", "图注":"caption figure table", "准确率":"accuracy",
    "对照组":"control group", "实验组":"treatment group", "显著":"significant",
    "阈值":"threshold", "置信区间":"confidence interval", "可信区间":"credible interval",
    "中位数":"median", "标准差":"standard deviation", "消融":"ablation", "随访":"follow up",
    "方法":"method", "论文":"paper", "时间":"time", "距离":"distance", "概率":"probability",
    "幅度":"amplitude", "检测":"detection", "数据集":"dataset", "两组":"groups",
}
STOP=set("a an the was is were are have for from this that into and of with study paper results our as to in on by".split())
TOKEN=re.compile(r"[a-z]+(?:\d+[a-z0-9]*)?|\d+(?:\.\d+)?|[\u3400-\u9fff]+",re.I)
MARK=re.compile(r"\[\d+(?:\s*[,，–—-]\s*\d+)*\]")
BOUNDARY=re.compile(r"[。！？；;]|[.!?](?=\s+[A-Z\u3400-\u9fff]|$)|[,，](?=\s*(?:whereas\b|but\b|但是|而另|但另|另一方面))")
ABBR=re.compile(r"\b(?:et al|fig|eq|dr|vs|e\.g|i\.e)\.$",re.I)


def tokens(value):
    value=unicodedata.normalize("NFKC",value).casefold().replace("-\n","")
    out=[]
    for t in TOKEN.findall(value):
        if "\u3400"<=t[0]<="\u9fff":
            out.extend(t[i:i+2] for i in range(max(1,len(t)-1)))
        elif t not in STOP:
            out.append(t)
    return out


def units(text,excluded=()):
    result=[]
    sections=[]
    pos=0
    fenced=None
    for line_no,line in enumerate(text.splitlines(keepends=True),1):
        base=pos
        pos+=len(line)
        bare=line.strip()
        if bare.startswith((chr(96)*3,"~~~")):
            fenced=None if fenced==bare[:3] else bare[:3]
            continue
        if fenced or not bare:
            continue
        h=HEADING.match(line)
        if h:
            depth=len(h[1])
            sections=[s for s in sections if s[0]<depth]+[(depth,h[2])]
            continue
        start=0
        for end in sorted({m.end() for m in BOUNDARY.finditer(line)}|{len(line)}):
            piece=line[start:end]
            if end<len(line.rstrip()) and ABBR.search(piece):
                continue
            left=base+start+len(piece)-len(piece.lstrip())
            start=end
            s=piece.strip()
            if not s or any(a<=left<b for a,b in excluded):
                continue
            key=f"u{len(result)+1}"
            result.append(dict(id=key,start=left,end=left+len(s),text=s,line=line_no,
                               section=" / ".join(v for _,v in sections),
                               markers=CITATION.findall(s),priority="evidence" if CITATION.search(s) or quantities(s)
                               or EMPIRICAL.search(s) or re.search(r"\d|研究|证实|据报道|首次|均会|常见|shows?|observed|demonstrat",s,re.I)
                               else "read"))
    return result


class Search:
    def __init__(self,cards,aliases=None):
        self.cards=cards
        self.aliases={**BASE_ALIASES,**(aliases or {})}
        self.tf=[]
        self.df=Counter()
        self.post=defaultdict(list)
        self.lens=[]
        for i,card in enumerate(cards):
            tf=Counter(tokens(card.get("caption","")+" "+card["quote"]))
            self.tf.append(tf)
            self.df.update(tf.keys())
            self.lens.append(sum(tf.values()))
            for w in tf:
                self.post[w].append(i)
        self.avg=sum(self.lens)/max(1,len(cards)) or 1

    def lexical(self,query):
        out=Counter()
        n=len(self.cards)
        for w in set(tokens(query)):
            idf=log(1+(n-self.df[w]+0.5)/(self.df[w]+0.5))
            for i in self.post.get(w,()):
                freq=self.tf[i][w]
                out[i]+=idf*(freq*2.2)/(freq+1.2*(.25+.75*self.lens[i]/self.avg))
        return out

    def find(self,query,context="",limit=5):
        query=MARK.sub(" ",query)
        expansions=" ".join(v if isinstance(v,str) else " ".join(v) for k,v in self.aliases.items() if k.casefold() in query.casefold())
        exact=self.lexical(query)
        broad=self.lexical(query+" "+expansions+" "+context[:160])
        identifiers=set(re.findall(r"(?<!\w)[A-Z][A-Z0-9-]{1,}(?!\w)|[A-Za-z]+[0-9][A-Za-z0-9-]+",query))
        digits=set(re.findall(r"\d+(?:\.\d+)?",query))
        typed=Counter()
        for i in exact.keys()|broad.keys():
            card=self.cards[i]
            s=card.get("caption","")+" "+card["quote"]
            score=sum(2 for t in identifiers if t.lower() in s.lower())
            score+=sum(1 for t in digits if re.search(r"(?<!\d)"+re.escape(t)+r"(?!\d)",s))
            if score:
                typed[i]=score+.01*broad[i]
        fused=Counter()
        for channel,weight in ((exact,1),(broad,1),(typed,.8)):
            for rank,i in enumerate(sorted(channel,key=lambda n:(-channel[n],n))[:70],1):
                fused[i]+=weight/(35+rank)
        ranked=sorted(fused,key=lambda i:(-fused[i],i))
        chosen=ranked[:limit]
        if re.search(r"表|图注|figure|table|\d+(?:\.\d+)?\s*(?:%|个百分点)|区间|对比",query,re.I):
            grids=[i for i in ranked if self.cards[i]["kind"]=="table" and broad[i]>0]
            decimals={t for t in digits if "." in t}
            def cell_hits(i):
                return sum(1 for t in decimals if re.search(r"(?<![\d.])"+re.escape(t)+r"(?![\d.])",self.cards[i]["quote"]))
            if grids:
                grid=max(grids,key=lambda i:(cell_hits(i),fused[i]))
                if cell_hits(grid):
                    chosen=([grid]+[i for i in chosen if i!=grid])[:limit]
                elif grid not in chosen:
                    chosen=chosen[:max(0,limit-1)]+[grid]
        return [self.cards[i]["id"] for i in chosen]


def compact(value):
    return re.sub(r"\W+","",unicodedata.normalize("NFKC",value).casefold())


def match_source(head,items):
    """Validate title near the document header, independently of identifiers in the bibliography."""
    norm=compact(head)
    found=[]
    for key,row in items.items():
        title=compact(row.get("title",""))
        if len(title)>=14 and title in norm:
            found.append((key,"title in source header"))
        elif row.get("DOI") and row["DOI"].casefold() in head[:1200].casefold():
            found.append((key,"DOI in source header"))
    return found

