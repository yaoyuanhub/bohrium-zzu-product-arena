"""Find repeatable column gaps and horizontal reading boundaries."""
import re
from statistics import median


def visual_key(item):
    return item["box"][1], item["box"][0]


def best_gutter(lines):
    if len(lines) < 6:
        return None
    boxes = [item["box"] for item in lines]
    xmin, xmax = min(b[0] for b in boxes), max(b[2] for b in boxes)
    height = median(b[3]-b[1] for b in boxes)
    by_top = sorted(boxes, key=lambda b: b[1])
    pairs = []
    for i, first in enumerate(by_top):
        for second in by_top[i+1:]:
            if second[1]-first[1] > .6*height:
                break
            a,b = sorted((first,second), key=lambda box: box[0])
            if b[0]-a[2] >= max(6,.55*height):
                pairs.append((a[2],b[0],round(a[1]/max(1,height))))
    best = None
    for step in range(31,70):
        x = xmin+(xmax-xmin)*step/100
        support = [(lo,hi,y) for lo,hi,y in pairs if lo<x<hi]
        votes = len({y for _,_,y in support})
        if votes<3:
            continue
        sides = [sum(b[edge]<=x-2 if edge==2 else b[edge]>=x+2 for b in boxes) for edge in (2,0)]
        crossed = sum(b[0]<x<b[2] for b in boxes)
        score = min(sides)-2*crossed
        if min(sides)<3 or score<=0:
            continue
        key = (score, votes, median(min(x-lo,hi-x) for lo,hi,_ in support), -abs(step-50))
        if not best or key>best[0]:
            best = key,x
    return best[1] if best else None


def sparse_gutter(items, width, height, size):
    """Use two independent paired bands only when their typography and edges agree."""
    text = [item for item in items if item.get("role")=="text"]
    rejected = []
    minimum_width = max(42,.095*width)
    gap_min = max(12,.028*width)
    best = None
    for step in range(30,71):
        cut = step*width/100
        left = [item for item in text if item["box"][2] <= cut]
        right = [item for item in text if item["box"][0] >= cut]
        if min(len(left),len(right))<2:
            continue
        pairs = []
        used = set()
        for a in left:
            b = min((item for item in right if item["id"] not in used),
                    key=lambda item:abs(a["box"][1]-item["box"][1]),default=None)
            if b and abs(a["box"][1]-b["box"][1])<=max(3,.45*height):
                pairs.append((a,b))
                used.add(b["id"])
        if len(pairs)<2:
            continue
        paired = [item for band in pairs for item in band]
        xa = max(a["box"][2] for a,_ in pairs)
        xb = min(b["box"][0] for _,b in pairs)
        top = min(item["box"][1] for item in paired)
        bottom = max(item["box"][3] for item in paired)
        between = [item for item in items if item["box"][0]<xb and item["box"][2]>xa and
                   item["box"][1]<bottom and item["box"][3]>top and
                   item["id"] not in {member["id"] for member in paired}]
        left_edges,right_edges = ([item["box"][0] for item in group] for group in zip(*pairs))
        edge_spread = [max(e)-min(e) for e in (left_edges,right_edges)]
        lengths = [median(item["box"][2]-item["box"][0] for item in group) for group in zip(*pairs)]
        sizes = [median(item.get("size",size) for item in group) for group in zip(*pairs)]
        candidate = {"method":"sparse_dual_band","gap":[xa,xb],"paired_line_ids":[
                     [a["id"],b["id"]] for a,b in pairs],"edge_spread":edge_spread,
                     "vertical_extent":[top,bottom],"median_widths":lengths,"median_sizes":sizes}
        list_items = any(re.match(r"^\s*(?:\(?\d{1,3}[.)]|[•▪◦])\s+",item["text"])
                         for item in paired)
        if xb-xa < gap_min or between or max(edge_spread)>max(6,.018*width):
            candidate["reason"] = "unstable edges or occupied gutter"
        elif len(pairs)>1 and max(a["box"][1] for a,_ in pairs)-min(a["box"][1] for a,_ in pairs)<height:
            candidate["reason"] = "paired bands overlap"
        elif min(lengths)<minimum_width or min(lengths)<.47*max(lengths) or min(sizes)<.83*max(sizes):
            candidate["reason"] = "asymmetric text measures or note typography"
        elif list_items:
            candidate["reason"] = "potential numbered list"
        else:
            key = (len(pairs),xb-xa,-abs((xa+xb)/2-width/2))
            if best is None or key>best[0]:
                best = key,(xa+xb)/2,candidate
        if "reason" in candidate:
            rejected.append(candidate)
    if best:
        return best[1],dict(best[2],accepted=True)
    if rejected:
        candidate = max(rejected,key=lambda item:len(item["paired_line_ids"]))
        return None,dict(candidate,accepted=False)
    return None,None


def three_gutters(items, width, height):
    starts = []
    likely = [item["box"] for item in items if item.get("role")=="text"
              and .13*width <= item["box"][2]-item["box"][0] <= .36*width]
    for box in sorted(likely):
        if not starts or box[0]-starts[-1][0][0]>max(8,.018*width):
            starts.append([])
        starts[-1].append(box)
    clusters = [group for group in starts if len(group)>=3]
    if len(clusters)!=3:
        return []
    edges = [median(b[0] for b in group) for group in clusters]
    if not all(.19*width<=y-x<=.43*width for x,y in zip(edges,edges[1:])):
        return []
    overlap = min(max(b[3] for b in g) for g in clusters)-max(min(b[1] for b in g) for g in clusters)
    if overlap<2*height:
        return []
    bounds = [(max(b[2] for b in left),min(b[0] for b in right)) for left,right in zip(clusters,clusters[1:])]
    return [(lo+hi)/2 for lo,hi in bounds] if all(hi-lo>=max(5,.013*width) for lo,hi in bounds) else []


def short_boundary(item, items, gutter, height, size):
    box = item["box"]
    if (item.get("role") not in {"heading","heading_candidate"} or item.get("size",0)<1.16*size
            or box[2]>=gutter):
        return False
    before, after = [[],[]], [[],[]]
    for other in items:
        if other.get("role")!="text":
            continue
        a = other["box"]
        side = 0 if a[2]<=gutter else 1 if a[0]>=gutter else None
        if side is None:
            continue
        if a[3]<=box[1]+1:
            before[side].append(a[3])
        elif a[1]>=box[3]-1:
            after[side].append(a[1])
        elif side==1:
            return False
    if any(len(group)<2 for group in before):
        return False
    ends = [max(group) for group in before]
    return all(after) or (bool(after[0]) and not after[1] and abs(ends[0]-ends[1])<=height
                          and box[1]-max(ends)>=1.25*height)


def reorder(items, width):
    """Return order, column assignments and explicit review reasons."""
    if len(items)<2:
        return items, {}, [], []
    body = [item for item in items if item.get("role")=="text"]
    height = median(i["box"][3]-i["box"][1] for i in (body or items))
    size = median(i.get("size",height) for i in (body or items))
    groups = [[]]
    bottom = float("-inf")
    for item in sorted(items,key=visual_key):
        if groups[-1] and item["box"][1]-bottom>max(38,3.5*height):
            groups.append([])
        groups[-1].append(item)
        bottom = max(bottom,item["box"][3])

    output, columns, issues, evidence = [], {}, [], []
    for group in groups:
        ids = {item["id"] for item in group}
        native = [item for item in items if item["id"] in ids]
        cuts = three_gutters(group,width,height)
        if not cuts:
            cut = best_gutter(group)
            cuts = [cut] if cut is not None else []
        if not cuts:
            cut, record = sparse_gutter(group,width,height,size)
            if record:
                evidence.append(record)
            cuts = [cut] if cut is not None else []
        if not cuts:
            output.extend(native)
            continue
        zones = [[] for _ in range(len(cuts)+1)]
        proposed, assignment = [], {}
        def flush():
            for zone in zones:
                proposed.extend(sorted(zone,key=visual_key))
                zone.clear()

        for item in group:
            x0,_,x1,_ = item["box"]
            crossed = sum(x0<cut<x1 for cut in cuts)
            if len(cuts)==2 and crossed==1:
                issues.append(f'{item["id"]}: object spans only part of the three-column area')
                break
            if crossed or (len(cuts)==1 and short_boundary(item,group,cuts[0],height,size)):
                flush()
                proposed.append(item)
                continue
            column = sum(x0>=cut for cut in cuts)
            assignment[item["id"]] = {"index":column+1,"count":len(cuts)+1}
            zones[column].append(item)
        else:
            flush()
            columns.update(assignment)
            output.extend(proposed)
            continue
        output.extend(native)
    if len(output)!=len(items) or {item["id"] for item in output}!={item["id"] for item in items}:
        return items, {}, ["reading order could not conserve all source items"], evidence
    return output, columns, issues, evidence
