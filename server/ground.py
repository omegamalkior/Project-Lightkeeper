"""Where one can walk in a place. The live server had a map of the ground for that, and the client has none. So the emulator
learns it while the player is there: where he walks the enemies can walk as well, and between him and an enemy that sees him
there is no wall. The client does the rest: it puts everybody on the ground when the height is wrong by a metre or two, also
on stairs and boxes, but it lets them walk through walls."""
import heapq
import math

STEP = 2.0  # metres: more than that from one square to the next is a wall or an abyss
LEDGE, SLOPE = 3.0, 0.1  # who stands higher up than that (metres, or a part of the distance) does not just walk down


def level(a, b):
    """Whether one can walk straight from a to b, if there is no wall. If not, one of them stands on a balcony or the like."""
    return abs(a[1] - b[1]) < max(LEDGE, math.dist(a, b) * SLOPE)


def lanes(spots, ways=(), most=4, far=14.0):
    """Where the enemies of a place can walk, as far as its level scripts tell it: [(from, to)]. Along the ways, and from each spot where somebody
    stands to the nearest ones (so many, so far away; ours). There can be a wall in between: the client lets them through."""
    found = [step for way in ways for step in zip(way, way[1:])]
    spots = list({tuple(round(v) for v in spot): spot for spot in (*spots, *(spot for way in ways for spot in way))}.values())
    for spot in spots:
        others = sorted((math.dist(spot, other), other) for other in spots
                        if other is not spot and abs(other[1] - spot[1]) < 0.8 * math.dist(spot, other))
        found += [(spot, other) for away, other in others[:most] if away < far]
    return found


class Ground:
    """What we know of a place: squares of a metre, and how high they are."""
    def __init__(self):
        self.heights = {}

    def learn(self, a, b, beside=0):
        """One can walk straight from a to b: the player has done it. beside: nothing is in the way there, nor so many metres
        to the left and to the right; the heights in between are a guess."""
        length = math.dist((a[0], a[2]), (b[0], b[2]))
        n = max(1, math.ceil(length * 2))
        right = ((b[2] - a[2]) / length, (a[0] - b[0]) / length) if length else (0.0, 0.0)
        for i in range(n + 1):
            x, y, z = (p + (q - p) * i / n for p, q in zip(a, b))
            for side in range(-beside, beside + 1):
                square = round(x + right[0] * side), round(z + right[1] * side)
                if not beside or square not in self.heights:
                    self.heights[square] = y

    def knows(self, a, b):
        """Whether one can walk straight from a to b, as far as we know."""
        n = max(1, math.ceil(math.dist((a[0], a[2]), (b[0], b[2])) * 2))
        before = a[1]
        for i in range(n + 1):
            height = self.heights.get((round(a[0] + (b[0] - a[0]) * i / n), round(a[2] + (b[2] - a[2]) * i / n)))
            if height is None or abs(height - before) > STEP:
                return False
            before = height
        return True

    def near(self, point):
        """The nearest square that we know, at most three metres away."""
        x, z = round(point[0]), round(point[2])
        return min(((i, j) for i in range(x - 3, x + 4) for j in range(z - 3, z + 4)
                    if abs(self.heights.get((i, j), math.inf) - point[1]) < 2 * STEP),
                   key=lambda s: math.dist(s, (point[0], point[2])), default=None)

    def way(self, a, b):
        """The points of a short way from a to b over squares that we know, or None."""
        start, end = self.near(a), self.near(b)
        if start is None or end is None:
            return None
        heights, came, cost, open_ = self.heights, {start: None}, {start: 0.0}, [(0.0, start)]
        while open_:
            _, here = heapq.heappop(open_)
            if here == end:
                break
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                there = here[0] + dx, here[1] + dz
                if abs(heights.get(there, math.inf) - heights[here]) > STEP:
                    continue
                more = cost[here] + math.hypot(dx, dz)
                if more < cost.get(there, math.inf):
                    came[there], cost[there] = here, more
                    heapq.heappush(open_, (more + math.dist(there, end), there))
        else:
            return None
        points = [list(b)]
        while here := came[here]:
            points.append([float(here[0]), heights[here], float(here[1])])
        points.reverse()
        straight, at = [], a  # leave out the points between which one can walk straight
        while points:
            last = next((i for i in range(len(points) - 1, 0, -1) if self.knows(at, points[i])), 0)
            at = points[last]
            straight.append(at)
            del points[:last + 1]
        return straight
