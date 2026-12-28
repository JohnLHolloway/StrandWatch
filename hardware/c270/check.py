"""Sanity checks for the supplied binary STLs. Python 3, no dependencies."""
from collections import Counter, defaultdict
from pathlib import Path
import struct


def inspect(part, count):
    raw = Path(__file__).with_name('SW-' + part + '.stl').read_bytes()
    n, = struct.unpack_from('<I', raw, 80)
    assert len(raw) == 84 + n * 50
    edges = Counter()
    graph = defaultdict(set)
    volume = 0
    for tri in struct.iter_unpack('<12fH', raw[84:]):
        a, b, c = tri[3:6], tri[6:9], tri[9:12]
        normal = [(b[i]-a[i])*(c[j]-a[j]) - (b[j]-a[j])*(c[i]-a[i])
                  for i,j in ((1,2),(2,0),(0,1))]
        assert sum(v*v for v in normal) > 0, (part, a, b, c)
        volume += sum(x*y for x,y in zip(normal, a)) / 6
        for v,w in ((a,b),(b,c),(c,a)):
            edges[v,w] += 1
            graph[v].add(w)
    assert all(n == 1 and edges[w,v] == 1 for (v,w), n in edges.items())
    assert volume > 0
    coords = list(zip(*graph))
    dims = [round(max(axis)-min(axis), 2) for axis in coords]
    assert min(coords[2]) == 0 and max(dims) <= 210
    remaining = set(graph)
    components = 0
    while remaining:
        todo = [remaining.pop()]
        components += 1
        while todo:
            for w in graph[todo.pop()]:
                if w in remaining:
                    remaining.remove(w)
                    todo.append(w)
    assert components == count
    print(f'{part}: {components} closed mesh(es), {n} triangles, {dims} mm, {volume/1000:.2f} cc')
    return volume


if __name__ == '__main__':
    boom = inspect('boom', 1)
    perch = inspect('perch', 1)
    inspect('gauge', 1)
    plate = inspect('plate', 2)
    assert abs(plate - boom - perch) < 0.1
