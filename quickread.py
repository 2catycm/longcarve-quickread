"""quickread: a discourse-preserving compression ladder for academic prose.

The ladder is **extractive by default**. Every rung keeps character offsets into
the source, so any sentence you read at level *k* can be walked back to the exact
bytes that produced it. That is the whole point: a lossy summary you cannot audit
is indistinguishable from a confident invention.

Levels
    L0  source blocks (headings, paragraphs, list items)
    L1  per paragraph: nucleus sentences kept, satellites marked (RST core)
    L2  discourse relations between adjacent nuclei, identical runs merged
    L3  per section: nucleus chain only
    L4  abstract: the highest-centrality nuclei, stitched
    L5  title: top content terms (still verbatim source tokens)

Theory behind the reduction rules is in DESIGN.md; the short version is that
deletion is constrained by rhetorical structure (Mann & Thompson 1988; Marcu
2000), relations are labelled with PDTB-3 senses, and the level budget is the
information-bottleneck trade-off made explicit and inspectable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# --- lexicon -----------------------------------------------------------------

SENSES = {
    "contrast": ["但是", "然而", "不过", "尽管", "虽然", "but", "however", "yet",
                 "although", "though", "whereas", "in contrast"],
    "cause": ["因为", "由于", "因此", "所以", "从而", "therefore", "thus", "hence",
              "because", "so that", "consequently"],
    "evidence": ["例如", "比如", "实验表明", "数据显示", "我们发现", "for example",
                 "e.g.", "we find", "we observe", "measured", "shows that",
                 "实验中", "统计上"],
    "elaboration": ["也就是说", "即", "具体来说", "that is", "i.e.", "specifically",
                    "in other words", "namely"],
    "sequence": ["首先", "其次", "然后", "最后", "first", "second", "then", "finally",
                 "next"],
    "conclusion": ["综上", "总之", "本文认为", "in summary", "overall", "to sum up",
                   "we argue", "we conclude"],
}

STOPWORDS = set("""的 了 是 在 和 与 及 或 对 从 到 为 以 而 也 就 都 这 那 其 之 被 把 一个 我们 本文
the a an of and or to in on for with as at by is are was were be been this that these those it its
we our you your they their not no but if then than so such can may might will would should could
""".split())

SENT_END = re.compile(r"(?<=[。！？!?;；])|(?<=[.;])\s+")
WORD = re.compile(r"[A-Za-z][A-Za-z-]{2,}|[\u4e00-\u9fff]{2,4}")
HEADING = re.compile(r"^(?:#{1,6}\s+(.*)|\\(?:sub)*section\*?\{(.*)\}\s*|\\paragraph\{(.*)\}\s*)$")


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def sense_of(text: str) -> str | None:
    low = text.lower()
    for sense, cues in SENSES.items():
        for cue in cues:
            if cue in low:
                return sense
    return None


def content_terms(text: str) -> list[str]:
    return [w for w in WORD.findall(text) if w.lower() not in STOPWORDS]


# --- model -------------------------------------------------------------------


@dataclass
class Node:
    id: str
    level: int
    kind: str
    text: str
    src: list[list[int]] = field(default_factory=list)
    sense: str | None = None
    role: str = "nucleus"
    children: list[str] = field(default_factory=list)
    generative: bool = False

    def as_dict(self) -> dict:
        return {
            "id": self.id, "level": self.level, "kind": self.kind,
            "role": self.role, "sense": self.sense, "generative": self.generative,
            "src": self.src, "sha": sha(self.text), "text": self.text,
            "children": self.children,
        }


def _emit_sentence(text: str, a: int, b: int, base: int, out: list) -> None:
    segment = text[a:b]
    lead = len(segment) - len(segment.lstrip())
    body = segment.strip()
    if body:
        out.append((body, base + a + lead, base + a + lead + len(body)))


def split_sentences(text: str, base: int) -> list[tuple[str, int, int]]:
    """Return (sentence, start, end) with absolute offsets into the source.

    Hand-rolled instead of ``re.split``: a regex that consumes the separator also
    consumes its bytes, and every later offset silently drifts. Offsets are the
    only reason this tool exists, so they are computed by scanning, never by
    splitting.
    """
    out: list[tuple[str, int, int]] = []
    start = 0
    index = 0
    while index < len(text):
        char = text[index]
        cut = char in "。！？!?;；" or (
            char == "." and (index + 1 == len(text) or text[index + 1] in " \n\t"))
        if cut:
            _emit_sentence(text, start, index + 1, base, out)
            start = index + 1
        index += 1
    _emit_sentence(text, start, len(text), base, out)
    return out


def parse_blocks(text: str) -> tuple[Node, list[Node]]:
    doc = Node("L0:doc", 0, "doc", text, [[0, len(text)]])
    blocks: list[Node] = []
    pos = 0
    section = 0
    for chunk in text.split("\n"):
        start = pos
        pos += len(chunk) + 1
        body = chunk.strip()
        if not body:
            continue
        heading = HEADING.match(body)
        if heading:
            section += 1
            label = next((g for g in heading.groups() if g), "").strip()
            node = Node(f"L0:s{section}", 0, "heading", label,
                        [[start + chunk.index(body), start + chunk.index(body) + len(body)]])
            node.children = [f"section-{section}"]
            blocks.append(node)
            continue
        kind = "item" if re.match(r"^([-*+]|\d+[.)])\s+", body) else "para"
        offset = chunk.index(body)
        blocks.append(Node(f"L0:b{len(blocks) + 1}", 0, kind, body,
                           [[start + offset, start + offset + len(body)]]))
    doc.children = [b.id for b in blocks]
    return doc, blocks


# --- rungs -------------------------------------------------------------------


def l1_paragraphs(blocks: list[Node]) -> list[Node]:
    """Keep nucleus sentences, demote satellites. Extractive: text is a source slice."""
    out: list[Node] = []
    for block in blocks:
        if block.kind == "heading":
            continue
        sentences = split_sentences(block.text, block.src[0][0])
        if not sentences:
            continue
        terms = {}
        for word in content_terms(block.text):
            terms[word.lower()] = terms.get(word.lower(), 0) + 1
        ranked = []
        for index, (sentence, start, end) in enumerate(sentences):
            score = sum(terms.get(w.lower(), 0) for w in content_terms(sentence))
            cue = sense_of(sentence)
            # A cue word is a signal about the sentence's job, not its importance:
            # evidence/purpose sentences explain a nucleus, they are not the point.
            role = "satellite" if cue in ("evidence", "elaboration") else "nucleus"
            if index == 0:
                role = "nucleus"
            ranked.append((role, score, index, sentence, start, end, cue))
        for role, score, index, sentence, start, end, cue in ranked:
            if role == "satellite" and len(ranked) > 2:
                out.append(Node(f"L1:{block.id}:s{index}", 1, "sentence", sentence,
                                [[start, end]], sense=cue, role="satellite"))
                continue
            out.append(Node(f"L1:{block.id}:s{index}", 1, "sentence", sentence,
                            [[start, end]], sense=cue, role="nucleus"))
    return out


def l2_relations(nodes: list[Node]) -> list[Node]:
    """Label the relation each nucleus bears to its predecessor; collapse equal runs.

    A run node covers every nucleus it contains, so coverage can only shrink as
    the ladder climbs. That is what makes "compression" checkable instead of
    rhetorical.
    """
    nuclei = [n for n in nodes if n.role == "nucleus"]
    if not nuclei:
        return []
    labels: list[str | None] = [None] + [sense_of(n.text) or "continuation"
                                         for n in nuclei[1:]]
    runs: list[tuple[str, list[Node]]] = []
    for index in range(1, len(nuclei)):
        sense = labels[index]
        if runs and runs[-1][0] == sense:
            runs[-1][1].append(nuclei[index])
        else:
            runs.append((sense, [nuclei[index - 1], nuclei[index]]))
    out: list[Node] = []
    for sense, members in runs:
        unique = list({n.id: n for n in members}.values())
        text = f"[{sense}×{len(members)}] {members[0].text[:50]}… → {members[-1].text[:50]}"
        out.append(Node(f"L2:{sense}:{sha('|'.join(n.id for n in unique))}", 2,
                        "relation", text, [s for n in unique for s in n.src],
                        sense=sense, children=[n.id for n in unique]))
    return out


def l3_sections(doc: Node, l1: list[Node]) -> list[Node]:
    """Per section, keep the nucleus chain only: the spine of the argument.

    Section boundaries come from the source, not from a model's judgement, so a
    rung can never quietly move a claim into the neighbouring argument.
    """
    headings = [b for b in getattr(doc, "_blocks", []) if b.kind == "heading"]
    bounds = [b.src[0][0] for b in headings] or [0]
    out: list[Node] = []
    buckets: dict[int, list[Node]] = {i: [] for i in range(len(bounds))}
    for node in l1:
        if node.role != "nucleus":
            continue
        index = max(i for i, start in enumerate(bounds) if node.src[0][0] >= start)
        buckets[index].append(node)
    for index, nodes in buckets.items():
        if not nodes:
            continue
        label = headings[index].text if index < len(headings) else "front matter"
        # keep the section's own claim, not every nucleus: heading terms decide
        # relevance, and a conclusion/cause sentence is the section's verdict.
        terms = {w.lower() for w in content_terms(label)}
        scored = []
        for position, node in enumerate(nodes):
            hits = sum(1 for w in content_terms(node.text) if w.lower() in terms)
            verdict = node.sense in ("conclusion", "cause")
            scored.append((verdict or hits > 0 or position == 0, hits, position, node))
        # Budget by ratio, not by constant: a section with 40 sentences and one with
        # 4 cannot both be "top 3". 25% of the section's nuclei, at least 2.
        budget = max(2, round(len(nodes) * 0.25))
        keep = [node for ok, _, _, node in scored if ok][:budget] or [nodes[0]]
        keep_ids = {n.id for n in keep}
        nodes = [n for n in nodes if n.id in keep_ids]
        text = " ".join(n.text for n in nodes)
        out.append(Node(f"L3:s{index}:{sha(label)}", 3, "section_spine", text,
                        [s for n in nodes for s in n.src],
                        children=[n.id for n in nodes]))
    return out


def l4_abstract(l3: list[Node], sentences: dict[str, Node], k: int = 5) -> Node:
    """Highest-centrality sentences *of the section spines*, stitched verbatim.

    L4 projects L3, not L1. Doing it from L1 looked better on short samples and
    broke monotonicity on a real paper section: a global top-5 can cover more text
    than the per-section spines it was supposed to summarize. Each rung must
    project the rung below it, or "compression" means nothing.
    """
    nuclei = [sentences[cid] for node in l3 for cid in node.children if cid in sentences]
    freq: dict[str, int] = {}
    for node in nuclei:
        for word in set(w.lower() for w in content_terms(node.text)):
            freq[word] = freq.get(word, 0) + 1
    scored = sorted(nuclei, key=lambda n: -sum(freq.get(w.lower(), 0)
                                               for w in set(content_terms(n.text))))
    chosen = scored[:k]
    chosen.sort(key=lambda n: n.src[0][0])  # keep reading order: order carries meaning
    text = " / ".join(n.text for n in chosen)
    return Node("L4:abstract", 4, "abstract", text, [s for n in chosen for s in n.src],
                children=[n.id for n in chosen])


def l5_title(abstract: Node, limit: int = 4) -> Node:
    freq: dict[str, int] = {}
    for word in content_terms(abstract.text):
        freq[word] = freq.get(word, 0) + 1
    terms = sorted(freq, key=lambda w: (-freq[w], w))[:limit]
    return Node("L5:title", 5, "title", " · ".join(terms), [], children=["L4:abstract"])


# --- assembly ----------------------------------------------------------------


def build(text: str) -> dict:
    doc, blocks = parse_blocks(text)
    doc._blocks = blocks
    l1 = l1_paragraphs(blocks)
    l2 = l2_relations(l1)
    l3 = l3_sections(doc, l1)
    l4 = l4_abstract(l3, {n.id: n for n in l1})
    l5 = l5_title(l4)
    nodes = [doc] + blocks + l1 + l2 + l3 + [l4, l5]
    by_id = {n.id: n for n in nodes}
    ladder = {level: [n.as_dict() for n in nodes if n.level == level]
              for level in range(6)}
    return {
        "source_bytes": len(text.encode("utf-8")),
        "source_sha": sha(text),
        "levels": ladder,
        "stats": {str(level): {
            "nodes": len(ladder[level]),
            "chars": sum(len(n["text"]) for n in ladder[level]),
            # coverage: how much of the source is still reachable from this rung
            "cover": len({i for n in ladder[level] for start, end in n["src"]
                          for i in range(start, end)}),
        } for level in range(6)},
        "by_id": by_id,
    }


def invariants(result: dict, text: str) -> list[str]:
    """Violations, not assertions: the ladder must be auditable, not merely plausible."""
    problems: list[str] = []
    for level in range(6):
        for node in result["levels"][level]:
            for start, end in node["src"]:
                if not (0 <= start < end <= len(text)):
                    problems.append(f"{node['id']}: offset out of range {start}:{end}")
                    continue
                if text[start:end] not in node["text"] and node["text"] not in text[start:end]:
                    if node["kind"] != "relation":
                        problems.append(f"{node['id']}: text not traceable to {start}:{end}")
    # monotonicity: the spine can only shrink as you climb
    widths = []
    for level in range(1, 6):
        nodes = result["levels"][level]
        if not nodes:
            continue
        spans = [s for n in nodes for s in n["src"]]
        coverage = len({i for start, end in spans for i in range(start, end)}) 
        widths.append((level, coverage))
    for (low_level, low), (high_level, high) in zip(widths, widths[1:]):
        if high > low:
            problems.append(f"L{high_level} covers more source than L{low_level} "
                            f"({high} > {low}): compression must be monotone")
    vocab = set(content_terms(text))
    for word in content_terms(result["levels"][5][0]["text"] if result["levels"][5] else ""):
        if word not in vocab:
            problems.append(f"title term {word!r} does not occur in the source")
    return problems


def report(result: dict) -> str:
    lines = [f"source: {result['source_bytes']} bytes  sha={result['source_sha']}"]
    base = result["source_bytes"] or 1
    for level in range(6):
        stats = result["stats"][str(level)]
        ratio = stats["cover"] / base
        lines.append(f"L{level}  nodes={stats['nodes']:>3}  chars={stats['chars']:>6}  "
                     f"covers={ratio:6.1%} of source")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="quickread", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    ladder = sub.add_parser("ladder", help="print the compression ladder")
    ladder.add_argument("path")
    ladder.add_argument("--level", type=int, default=None)
    ladder.add_argument("--json", action="store_true")

    check = sub.add_parser("check", help="verify dual invariants (traceability, monotonicity)")
    check.add_argument("path")

    expand = sub.add_parser("expand", help="print the source text behind a node id")
    expand.add_argument("path")
    expand.add_argument("node")

    args = parser.parse_args(argv)
    text = Path(args.path).read_text(encoding="utf-8")
    result = build(text)

    if args.command == "ladder":
        if args.json:
            payload = ([result["levels"][level] for level in range(6)]
                       if args.level is None else result["levels"][args.level])
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        print(report(result))
        levels = range(6) if args.level is None else [args.level]
        for level in levels:
            print(f"\n=== L{level}")
            for node in result["levels"][level]:
                flag = "" if node["role"] == "nucleus" else f"  ({node['role']})"
                print(f"  {node['id']:<22} {node['text'][:110]}{flag}")
        return 0

    if args.command == "check":
        problems = invariants(result, text)
        print(report(result))
        if problems:
            for problem in problems:
                print("VIOLATION:", problem)
            return 1
        print("OK: every rung is traceable and monotone")
        return 0

    node = result["by_id"].get(args.node)
    if node is None:
        print(f"no such node: {args.node}", file=sys.stderr)
        return 2
    for start, end in node.src:
        print(text[start:end])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
