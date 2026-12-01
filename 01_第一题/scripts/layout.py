from statistics import median


def best_gutter(lines):
    """Find a vertical gap recurring in text bands with peers on both sides."""
    if len(lines) < 6:
        return None
    boxes = [item["box"] for item in lines]
    xmin, xmax = min(b[0] for b in boxes), max(b[2] for b in boxes)
    height = median(b[3] - b[1] for b in boxes)
    pairs = []
    by_top = sorted(boxes, key=lambda b: b[1])
    for i, first in enumerate(by_top):
        for j in range(i + 1, len(by_top)):
            second = by_top[j]
            if second[1] - first[1] > 0.5 * height:
                break
            a, b = sorted((first, second), key=lambda box: box[0])
            if b[0] - a[2] > max(6, height * 0.65):
                pairs.append((a[2], b[0], round(a[1] / max(1, height / 2))))
    if not pairs:
        return None
    best = None
    for step in range(15, 86):
        x = xmin + (xmax - xmin) * step / 100
        support = [(lo, hi, band) for lo, hi, band in pairs if lo < x < hi]
        votes = len({band for _, _, band in support})
        if votes < 3:
            continue
        n_cross = sum(b[0] < x < b[2] for b in boxes)
        # A ragged line ending creates a gap in one row; repeated aligned
        # gaps in distinct rows give stronger evidence for a column split.
        clearance = median(min(x - lo, hi - x) for lo, hi, _ in support)
        key = (votes - 0.45 * n_cross, votes, clearance)
        if key[0] > 1 and (best is None or key > best[0]):
            best = key, x
    return best[1] if best else None


def reading_order(lines, depth=0):
    by_y = sorted(lines, key=lambda line: (line["box"][1], line["box"][0]))
    if depth == 0 and by_y:
        # A large blank in the native text layer can contain a full-width
        # raster figure. Its caption belongs to a different layout zone.
        typical_height = median(item["box"][3] - item["box"][1] for item in by_y)
        segments = [[]]
        bottom = by_y[0]["box"][1]
        for item in by_y:
            if item["box"][1] - bottom > max(36, 3.5 * typical_height):
                segments.append([])
            segments[-1].append(item)
            bottom = max(bottom, item["box"][3])
        if len(segments) > 1:
            return [item for segment in segments for item in reading_order(segment, 1)]
    gutter = best_gutter(by_y) if depth < 3 else None
    if gutter is None:
        return by_y
    result = []
    left, right = [], []
    for item in by_y:
        x0, _, x1, _ = item["box"]
        if x0 < gutter < x1:
            result.extend(reading_order(left, depth + 1))
            result.extend(reading_order(right, depth + 1))
            result.append(item)
            left, right = [], []
        elif x1 <= gutter:
            left.append(item)
        else:
            right.append(item)
    result.extend(reading_order(left, depth + 1))
    result.extend(reading_order(right, depth + 1))
    return result
