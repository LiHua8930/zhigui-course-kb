"""知识点依赖图：环检测、拓扑排序、前置/后继查询与中心度。

约定：边 ``A → B`` 表示「A 是 B 的前置知识」（先学 A 才能学 B）。
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple


class DependencyGraph:
    def __init__(self, edges: Iterable[Tuple[str, str, int]]) -> None:
        self.edges: List[Tuple[str, str, int]] = list(edges)
        self.adj: Dict[str, List[str]] = defaultdict(list)      # 前置 → 后继
        self.radj: Dict[str, List[str]] = defaultdict(list)     # 后继 → 前置
        self.nodes: Set[str] = set()
        for src, dst, _strength in self.edges:
            self.adj[src].append(dst)
            self.radj[dst].append(src)
            self.nodes.add(src)
            self.nodes.add(dst)

    # ---- 校验 -----------------------------------------------------------
    def detect_cycles(self) -> List[List[str]]:
        """返回所有检测到的环（每个环为节点列表）。使用 DFS 三色标记。"""
        WHITE, GRAY, BLACK = 0, 1, 2
        color: Dict[str, int] = {n: WHITE for n in self.nodes}
        stack: List[str] = []
        cycles: List[List[str]] = []

        def dfs(node: str) -> None:
            color[node] = GRAY
            stack.append(node)
            for nxt in self.adj.get(node, []):
                if color.get(nxt, WHITE) == WHITE:
                    dfs(nxt)
                elif color.get(nxt) == GRAY:
                    idx = stack.index(nxt)
                    cycles.append(stack[idx:] + [nxt])
            stack.pop()
            color[node] = BLACK

        for node in list(self.nodes):
            if color.get(node, WHITE) == WHITE:
                dfs(node)
        return cycles

    def validate(self) -> Dict:
        cycles = self.detect_cycles()
        self_loops = [e for e in self.edges if e[0] == e[1]]
        return {
            "valid": not cycles and not self_loops,
            "cycle_count": len(cycles),
            "cycles": cycles[:20],
            "self_loops": [{"from": e[0], "to": e[1]} for e in self_loops],
            "node_count": len(self.nodes),
            "edge_count": len(self.edges),
        }

    # ---- 拓扑 -----------------------------------------------------------
    def topo_sort(self, subset: Optional[Iterable[str]] = None) -> List[str]:
        """对给定节点子集做拓扑排序（Kahn）。存在环时，环内节点追加到末尾。"""
        nodes = set(subset) if subset is not None else set(self.nodes)
        indeg: Dict[str, int] = {n: 0 for n in nodes}
        for src, dst, _ in self.edges:
            if src in nodes and dst in nodes:
                indeg[dst] += 1
        queue = deque(sorted(n for n in nodes if indeg[n] == 0))
        ordered: List[str] = []
        while queue:
            node = queue.popleft()
            ordered.append(node)
            for nxt in self.adj.get(node, []):
                if nxt in nodes:
                    indeg[nxt] -= 1
                    if indeg[nxt] == 0:
                        queue.append(nxt)
        if len(ordered) < len(nodes):
            ordered.extend(sorted(nodes - set(ordered)))
        return ordered

    # ---- 关系查询 -------------------------------------------------------
    def prerequisites(self, kp_id: str, max_depth: int = 3) -> Dict[str, int]:
        """返回 kp_id 的所有前置知识及其最短距离。"""
        return self._bfs(kp_id, self.radj, max_depth)

    def dependents(self, kp_id: str, max_depth: int = 3) -> Dict[str, int]:
        """返回 kp_id 的所有后继（依赖它的知识点）及其最短距离。"""
        return self._bfs(kp_id, self.adj, max_depth)

    def _bfs(self, start: str, graph: Dict[str, List[str]], max_depth: int) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        queue = deque([(start, 0)])
        seen = {start}
        while queue:
            node, d = queue.popleft()
            if d >= max_depth:
                continue
            for nxt in graph.get(node, []):
                if nxt in seen:
                    continue
                seen.add(nxt)
                dist[nxt] = d + 1
                queue.append((nxt, d + 1))
        return dist

    def in_degree(self) -> Dict[str, int]:
        """被依赖次数（越高的知识点越基础/越重要）。"""
        deg: Dict[str, int] = {n: 0 for n in self.nodes}
        for _src, dst, _ in self.edges:
            deg[dst] = deg.get(dst, 0) + 1
        return deg

    def out_degree(self) -> Dict[str, int]:
        deg: Dict[str, int] = {n: 0 for n in self.nodes}
        for src, _dst, _ in self.edges:
            deg[src] = deg.get(src, 0) + 1
        return deg

    def criticality(self) -> Dict[str, float]:
        """基础知识重要度：入度归一化（被越多知识点依赖越基础）。"""
        deg = self.in_degree()
        if not deg:
            return {}
        mx = max(deg.values()) or 1
        return {n: v / mx for n, v in deg.items()}

    def to_json(self) -> Dict:
        return {
            "nodes": sorted(self.nodes),
            "edges": [{"from": s, "to": d, "strength": st} for s, d, st in self.edges],
        }


def build_graph_from_edges(edges: Sequence[Tuple[str, str, int]]) -> DependencyGraph:
    return DependencyGraph(edges)
