"""Tiny explicit graphs for checking universal termination and first arrival."""


def _universal(graph, starts, target=None):
    """Enumerate paths until a first hit, a dead end, or a repeated vertex."""
    def visit(node, path):
        if node == target:
            return True
        if node in path:
            return False  # This suffix can repeat forever.
        if not graph[node]:
            return target is None
        return all(visit(child, path | {node}) for child in graph[node])

    return all(visit(root, set()) for root in starts)


def _operations(graph, choice):
    # By default a single allowed command has all the listed outcomes.
    # For binary choices the position instead selects a context or a command.
    operations = {}
    for node, children in graph.items():
        routes = (0, 1) if choice != "many" else (0,)
        for route in routes:
            op = "alternate" if choice == "command" and route else "step"
            when = ["eq", "$node", node]
            if choice == "context":
                when = ["and", when, ["eq", "@route", route]]
            outcomes = children if choice == "many" else children[route:route + 1]
            rule = {"id": f"Rule_{node}_{route}", "from": ["Edges"], "when": when,
                    "decision": "allow" if outcomes else "deny"}
            if outcomes:
                effect = "change"
                if node in outcomes:
                    effect = "same" if len(outcomes) == 1 else "either"
                rule.update(writes=["node"], post=["one_of", "^node", *outcomes],
                            many=len(outcomes) > 1, effect=effect)
            operations.setdefault(op, []).append(rule)
    return operations


def _case(name, starts, graph, choice="many"):
    model = {
        "name": name, "version": "1",
        "scope": {"inside": "有限图上的任意允许步。", "outside": "拒绝、等待和公平性。"},
        "sources": {
            "Graph": {"kind": "domain", "text": f"初态为 {starts}，各点允许的后继为 {graph}。"},
            "Goal": {"kind": "contract", "text": "从某个初态可以到达 F。", "requires": ["reach"]},
        },
        "relations": {"Edges": {"from": ["Graph"], "vars": ["node"],
                                "meaning": "只允许沿列出的有向边前进，包含显式自环。"}},
        "state": {"node": list(graph)},
        "context": {"route": [0, 1]} if choice == "context" else {},
        "initial": {"from": ["Graph"], "test": ["one_of", "$node", *starts]},
        "invariants": {},
        "operations": _operations(graph, choice),
        "goals": {"Finish": {"kind": "reach", "from": ["Goal"], "target": ["eq", "$node", "F"]}},
        "questions": [],
        "finite_reason": "顶点和每步的选择均已穷举。",
    }
    return model, _universal(graph, starts), _universal(graph, starts, "F")


def cases():
    """Yield (spec_only model, all executions halt, all maximal executions hit F)."""
    yield _case("initial_target", ("F",), {"F": ()})
    yield _case("initial_target_loop", ("F",), {"F": ("F",)})
    yield _case("diamond", ("S",), {"S": ("A", "B"), "A": ("J",), "B": ("J",),
                                    "J": ("F",), "F": ()})
    yield _case("retry", ("S",), {"S": ("F", "S"), "F": ()})
    yield _case("dead_branch", ("S",), {"S": ("F", "D"), "D": (), "F": ()})
    yield _case("mixed_starts", ("F", "D"), {"F": (), "D": ()})
    yield _case("converging_starts", ("A", "B"), {"A": ("B",), "B": ("F",), "F": ()},
                choice="context")
    yield _case("after_target_dead", ("S",), {"S": ("F",), "F": ("D",), "D": ()})
    yield _case("after_target_loop", ("S",), {"S": ("F",), "F": ("L",), "L": ("L",)})
    yield _case("unreachable_cycle", ("S",), {"S": ("F",), "F": (), "X": ("Y",), "Y": ("X",)})
    yield _case("command_trap", ("S",), {"S": ("F", "L"), "L": ("L",), "F": ()},
                choice="command")
    # Either fixed route reaches F. Switching routes on each step can avoid it.
    yield _case("alternating_routes", ("S",), {"S": ("A", "F"), "A": ("F", "S"), "F": ()},
                choice="context")
