"""Order physical lines by supported gutters and section boundaries."""
from itertools import combinations
from statistics import median


def visual(line):
    return (line["bbox"][1], line["bbox"][0])


def height(line):
    return line["bbox"][3] - line["bbox"][1]


def overlaps(columns):
    return min(max(r["bbox"][3] for r in group) for group in columns) - max(
        min(r["bbox"][1] for r in group) for group in columns)


def short_headings(lines, width, tables):
    body = [r for r in lines if r["role"] == "body"]
    sizes = [span["size"] for r in body for span in r.get("spans", ())]
    if not sizes:
        return []
    normal = median(sizes)
    left = [r["bbox"] for r in body if r["bbox"][2] < width * .55]
    right = [r["bbox"] for r in body if r["bbox"][0] > width * .48]
    result = []
    for r in lines:
        x0, top, x1, bottom = r["bbox"]
        if (r["role"] not in {"heading", "heading_candidate"} or x0 > width * .28 or x1 > width * .49
                or max((s["size"] for s in r.get("spans", ())), default=0) < normal * 1.16):
            continue
        if any(a <= x0 <= c and b <= top <= d for t in tables if "bbox" in t for a,b,c,d in [t["bbox"]]):
            continue
        if any(a[3] > top - .85 * normal and a[1] < bottom + .85 * normal for a in right):
            continue
        before = [[a[3] for a in side if a[3] <= top] for side in (left, right)]
        after = [sum(a[1] >= bottom for a in side) for side in (left, right)]
        if min(map(len, before)) < 2:
            continue
        ends = [max(side) for side in before]
        balanced = abs(ends[0] - ends[1]) <= normal and top - max(ends) >= 1.6 * normal
        if min(after) >= 2 or (after[0] and not after[1] and balanced):
            result.append(r)
    return sorted(result, key=visual)


def three_cuts(lines, width):
    clusters = []
    for row in sorted(lines, key=lambda r: r["bbox"][0]):
        left, _, right, _ = row["bbox"]
        if not (.13 * width <= right-left <= .36 * width and len(row["text"].strip()) >= 16):
            continue
        if not clusters or left - clusters[-1][0]["bbox"][0] > .018 * width:
            clusters.append([])
        clusters[-1].append(row)

    best = (0, ())
    for groups in combinations((group for group in clusters if len(group) >= 3), 3):
        starts = [g[0]["bbox"][0] for g in groups]
        if starts[0] > .23 * width or any(not .19 * width <= b-a <= .43 * width
                                          for a, b in zip(starts, starts[1:])):
            continue
        ends = [max(r["bbox"][2] for r in g) for g in groups[:-1]]
        spaces = list(zip(ends, starts[1:]))
        if any(b-a < max(5, .013 * width) for a, b in spaces):
            continue
        if overlaps(groups) < 2 * median(height(r) for g in groups for r in g):
            continue
        best = max(best, (sum(map(len, groups)), tuple((a+b)/2 for a,b in spaces)))
    return best[1]


def two_cut(lines, width):
    viable = []
    for percent in range(31, 71, 2):
        x = width * percent / 100
        left = [r for r in lines if r["bbox"][2] < x - 2]
        right = [r for r in lines if r["bbox"][0] > x + 2]
        short = min(len(left), len(right))
        if short < 2 or overlaps((left, right)) <= 0:
            continue
        score = short - 2 * (len(lines) - len(left) - len(right))
        gap = min(r["bbox"][0] for r in right) - max(r["bbox"][2] for r in left)
        if score >= 0:
            viable.append((score, gap, -abs(percent-50), x))
    return (max(viable)[-1],) if viable else ()


def split_bands(lines, cuts, tolerance, key):
    breaks, remaining = [], []
    for row in lines:
        left, _, right, _ = row["bbox"]
        crossed = sum(left < x + tolerance and right > x - tolerance for x in cuts)
        if len(cuts) == 2 and crossed == 1:
            return None
        (breaks if crossed else remaining).append(row)
    order = []
    for divider in [*sorted(breaks, key=key), None]:
        stop = divider["bbox"][1] if divider is not None else float("inf")
        pending, columns = [], [[] for _ in range(len(cuts)+1)]
        for row in remaining:
            if (row["bbox"][1] + row["bbox"][3])/2 >= stop:
                pending.append(row)
                continue
            x = row["bbox"][2] if len(cuts) == 1 else row["bbox"][0]
            index = sum(x >= cut for cut in cuts)
            columns[index].append(row)
        for index, group in enumerate(columns, 1):
            for row in sorted(group, key=key):
                row["column"] = index
                order.append(row)
        if divider is not None:
            divider["column"] = "span"
            order.append(divider)
        remaining = pending
    return order


def arrange(lines, width, tables):
    dividers = short_headings(lines, width, tables)
    if dividers:
        remaining = list(lines)
        ordered = []
        for heading in dividers:
            larger = []
            earlier = []
            for row in remaining:
                if row is heading:
                    continue
                partition = earlier if (row["bbox"][1] + row["bbox"][3])/2 < heading["bbox"][1] else larger
                partition.append(row)
            ordered.extend(arrange(earlier, width, tables))
            heading["column"] = "span"
            ordered.append(heading)
            remaining = larger
        return ordered + arrange(remaining, width, tables)
    if len(lines) < 4:
        return sorted(lines, key=visual)
    if len(lines) >= 9 and not any("bbox" in table for table in tables):
        cuts = three_cuts(lines, width)
        if cuts:
            ordered = split_bands(lines, cuts, 0, visual)
            if ordered is not None:
                return ordered

    def baseline(row):
        y, x = visual(row)
        return round(y, 1), x

    cuts = two_cut(lines, width)
    return split_bands(lines, cuts, 2.0001, baseline) if cuts else sorted(lines, key=baseline)
