"""Small deterministic max-flow solver, using integers to avoid float drift."""
from collections import deque


class FlowGraph:
    def __init__(self) -> None:
        self._residual = {}  # node -> {neighbour: remaining capacity}
        self._capacity = {}  # (source, target) -> original capacity

    def add_edge(self, source, target, capacity: int) -> None:
        self._capacity[source, target] = (
            self._capacity.get((source, target), 0) + capacity)
        forward = self._residual.setdefault(source, {})
        forward[target] = forward.get(target, 0) + capacity
        self._residual.setdefault(target, {}).setdefault(source, 0)

    def augment(self, source, sink) -> None:
        """Push as much extra flow as possible (Edmonds-Karp). Paths may
        reroute earlier flow but never take it away from an earlier sink edge."""
        while True:
            parent = {source: None}
            queue = deque([source])
            while queue and sink not in parent:
                node = queue.popleft()
                for neighbour, room in self._residual.get(node, {}).items():
                    if room > 0 and neighbour not in parent:
                        parent[neighbour] = node
                        queue.append(neighbour)
            if sink not in parent:
                return
            path, node = [], sink
            while parent[node] is not None:
                path.append((parent[node], node))
                node = parent[node]
            amount = min(self._residual[a][b] for a, b in path)
            for a, b in path:
                self._residual[a][b] -= amount
                self._residual[b][a] += amount

    def block(self, source, target) -> None:
        """Forbid further flow on an edge, keeping what already uses it."""
        room = self._residual.get(source, {}).get(target, 0)
        if (source, target) in self._capacity:
            self._capacity[source, target] -= room
            self._residual[source][target] = 0

    def flow(self, source, target) -> int:
        original = self._capacity.get((source, target), 0)
        return max(0, original - self._residual.get(source, {}).get(target, 0))
