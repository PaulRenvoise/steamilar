import re

from dataclasses import dataclass


@dataclass(frozen=True)
class Query:
    tags: list[Tag]

    def __str__(self) -> str:
        formatted_terms: list[str] = []

        for term in self.tags:
            if term.is_negative:
                formatted_terms.append(f"NOT {term.name}")
            elif term.is_optional:
                formatted_terms.append(f"OPTIONAL {term.name}")
            else:
                formatted_terms.append(term.name)

        return " AND ".join(formatted_terms)

    def __iter__(self):
        return iter(self.tags)

    def __add__(self, other: list[Tag]) -> "Query":
        return Query(tags=self.tags + other)


@dataclass(frozen=True)
class Tag:
    name: str
    is_negative: bool = False
    is_optional: bool = False


@dataclass
class Node:
    kind: str  # 'and' | 'or' | 'not' | 'tag'
    left: "Node | None" = None
    right: "Node | None" = None
    tag: "Tag | None" = None


CRE_TOKEN = re.compile(
    r"""
    \s*(?:
        (?P<LP>\()|
        (?P<RP>\))|
        (?P<AND>\bAND\b|&&)|
        (?P<OR>\bOR\b|\|\|)|
        (?P<NOT>\bNOT\b|!)|
        (?P<OPTIONAL>\bOPTIONAL\b|\?)|
        (?P<TAG>"[^"]+"|'[^']+'|[^()\s]+)
    )
""",
    re.IGNORECASE | re.VERBOSE,
)


# Pratt parser with precedence: NOT/OPTIONAL > AND > OR
def parse(expression: str) -> list[Query]:
    tokens = tokenize(expression)
    position = 0

    def peek():
        return tokens[position] if position < len(tokens) else None

    def eat(kind=None):
        nonlocal position

        t = peek()
        if not t:
            return None

        if kind and t[0] != kind:
            return None

        position += 1

        return t

    def parse_primary():
        t = peek()
        if not t:
            raise ValueError("Unexpected end")

        if t[0] == "LP":
            eat("LP")

            n = parse_or()
            if not eat("RP"):
                raise ValueError("Missing )")

            return n

        if t[0] == "NOT":
            eat("NOT")

            return Node(kind="not", left=parse_primary())

        # OPTIONAL as a high-precedence prefix on a single tag (or NOT tag)
        if t[0] == "OPTIONAL":
            eat("OPTIONAL")

            u = peek()
            if not u:
                raise ValueError("OPTIONAL must be followed by a tag")

            if u[0] == "NOT":
                eat("NOT")

                v = eat("TAG")
                if not v:
                    raise ValueError("OPTIONAL NOT must be followed by a tag")

                return Node(kind="tag", tag=Tag(name=v[1], is_negative=True, is_optional=True))

            v = eat("TAG")
            if not v:
                raise ValueError("OPTIONAL must be followed by a tag")

            return Node(kind="tag", tag=Tag(name=v[1], is_negative=False, is_optional=True))

        if t[0] == "TAG":
            eat("TAG")

            return Node(kind="tag", tag=Tag(name=t[1], is_negative=False))

        raise ValueError(f"Unexpected token: {t}")

    def parse_and():
        n = parse_primary()
        while True:
            t = peek()
            if t and t[0] == "AND":
                eat("AND")

                n = Node(kind="and", left=n, right=parse_primary())
            else:
                break

        return n

    def parse_or():
        n = parse_and()
        while True:
            t = peek()
            if t and t[0] == "OR":
                eat("OR")

                n = Node(kind="or", left=n, right=parse_and())
            else:
                break

        return n

    ast = parse_or()

    if position != len(tokens):
        raise ValueError("Trailing tokens")

    dnf = _to_dnf(ast)
    queries = _collect_conjuncts(dnf)

    return queries


def tokenize(expression: str) -> list[tuple[str, str]]:
    i = 0
    out = []
    while i < len(expression):
        m = CRE_TOKEN.match(expression, i)
        if not m:
            raise ValueError(f"Token error near: {expression[i : i + 32]}")

        i = m.end()
        g = m.lastgroup
        v = m.group(g)

        if g == "TAG":
            v = v.strip()
            if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                v = v[1:-1]

            # Support glued prefix like ?nonlinear → OPTIONAL + TAG
            if v.startswith("?") and len(v) > 1:
                out.append(("OPTIONAL", "?"))
                v = v[1:]

            out.append(("TAG", v))
        elif g in ("AND", "OR", "NOT", "LP", "RP", "OPTIONAL"):
            out.append((g.upper(), v.upper()))

    return out


# Distribute OR over AND to get DNF: OR of AND-clauses
def _to_dnf(n: Node) -> Node:
    n = _to_nnf(n)

    if n.kind == "tag":
        return n

    if n.kind == "and":
        a = _to_dnf(n.left)
        b = _to_dnf(n.right)
        if a.kind == "or":
            return Node(
                kind="or",
                left=_to_dnf(Node(kind="and", left=a.left, right=b)),
                right=_to_dnf(Node(kind="and", left=a.right, right=b)),
            )

        if b.kind == "or":
            return Node(
                kind="or",
                left=_to_dnf(Node(kind="and", left=a, right=b.left)),
                right=_to_dnf(Node(kind="and", left=a, right=b.right)),
            )

        return Node(kind="and", left=a, right=b)

    if n.kind == "or":
        return Node(kind="or", left=_to_dnf(n.left), right=_to_dnf(n.right))

    return n


# Push NOT down to literals (NNF)
def _to_nnf(n: Node) -> Node:
    if n.kind == "not":
        c = n.left
        if c is not None and c.kind == "tag":
            # Flip negative, preserve optional
            return Node(kind="tag", tag=Tag(c.tag.name, not c.tag.is_negative, c.tag.is_optional))

        if c.kind == "and":
            return Node(
                kind="or",
                left=_to_nnf(Node(kind="not", left=c.left)),
                right=_to_nnf(Node(kind="not", left=c.right)),
            )

        if c.kind == "or":
            return Node(
                kind="and",
                left=_to_nnf(Node(kind="not", left=c.left)),
                right=_to_nnf(Node(kind="not", left=c.right)),
            )

        if c.kind == "not":
            return _to_nnf(c.left)

        raise ValueError("Bad NOT")

    if n.kind in ("and", "or"):
        return Node(
            kind=n.kind,
            left=_to_nnf(n.left),
            right=_to_nnf(n.right),
        )

    return n


def _collect_conjuncts(node: Node) -> list[Query]:
    # node is DNF: OR of ANDs (or a single literal/AND)
    def flat_and(n: Node) -> list[Tag]:
        if n.kind == "tag":
            return [n.tag]

        if n.kind == "and":
            return flat_and(n.left) + flat_and(n.right)

        raise ValueError("Expected conjunction")

    queries: list[Query] = []

    def walk(n: Node):
        if n.kind == "or":
            walk(n.left)
            walk(n.right)
        elif n.kind in ("and", "tag"):
            tags = flat_and(n)
            queries.extend(_expand_optionals(tags))
        else:
            raise ValueError("Unexpected in DNF")

    walk(node)

    return queries


def _expand_optionals(tags: list[Tag]) -> list[Query]:
    """Expand optionals: each optional literal doubles the clause (with and without it)."""
    required_tags = [t for t in tags if not t.is_optional]
    optional_tags = [t for t in tags if t.is_optional]

    queries = [Query(tags=required_tags)]
    for optional_tag in optional_tags:
        expanded_queries = []

        for base_query in queries:
            expanded_queries.append(base_query)
            expanded_queries.append(base_query + [optional_tag])

        queries = expanded_queries

    return queries
