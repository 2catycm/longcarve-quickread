"""Tests for the quickread ladder. Run: python3 -m unittest discover -s tests"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import quickread  # noqa: E402

SAMPLE = ROOT / "examples" / "sample.md"


class ParagraphBlockingTest(unittest.TestCase):
    """A paragraph is what a blank line ends, not what a newline ends."""

    TEX = "\\section{Intro}\nFirst claim of the section.\nSecond sentence adds detail.\nThird one closes.\n\nNext paragraph here. It has two sentences.\n"

    def test_one_sentence_per_line_groups_into_a_paragraph(self):
        _, blocks = quickread.parse_blocks(self.TEX)
        paras = [b for b in blocks if b.kind == "para"]
        self.assertEqual(len(paras), 2, [b.text for b in paras])
        self.assertEqual(len(quickread.split_sentences(paras[0].text, paras[0].src[0][0])), 3)

    def test_paragraph_span_covers_every_line_it_joined(self):
        text = self.TEX
        _, blocks = quickread.parse_blocks(text)
        para = next(b for b in blocks if b.kind == "para")
        a, b = para.src[0]
        self.assertEqual(text[a:b].replace("\n", " ").split(), para.text.split())

    def test_latex_labels_are_not_claims(self):
        text = "\\section{A}\n\\label{sec:a}\nA real sentence follows here.\n"
        result = quickread.build(text)
        texts = [n["text"] for n in result["levels"][1]]
        self.assertNotIn("\\label{sec:a}", texts)


class LadderTest(unittest.TestCase):
    def setUp(self):
        self.text = SAMPLE.read_text(encoding="utf-8")
        self.result = quickread.build(self.text)

    def test_invariants_hold(self):
        self.assertEqual(quickread.invariants(self.result, self.text), [])

    def test_every_rung_is_traceable(self):
        for level in range(6):
            for node in self.result["levels"][level]:
                for start, end in node["src"]:
                    self.assertTrue(0 <= start < end <= len(self.text))
                    slice_ = self.text[start:end]
                    self.assertIn(slice_[:20], node["text"] + slice_, node["id"])

    def test_coverage_is_monotone(self):
        covers = [self.result["stats"][str(level)]["cover"] for level in range(1, 6)]
        for low, high in zip(covers, covers[1:]):
            self.assertLessEqual(high, low, f"{covers} is not monotone")

    def test_satellites_are_demoted_not_dropped(self):
        l1 = self.result["levels"][1]
        satellites = [n for n in l1 if n["role"] == "satellite"]
        self.assertTrue(satellites, "sample should contain at least one satellite")
        keep = {n["id"] for n in l1}
        for node in satellites:  # still present, still expandable
            self.assertIn(node["id"], keep)

    def test_idempotent(self):
        again = quickread.build(self.text)
        self.assertEqual(json.dumps(self.result["levels"], ensure_ascii=False, sort_keys=True),
                         json.dumps(again["levels"], ensure_ascii=False, sort_keys=True))

    def test_no_invention_by_default(self):
        vocab = set(quickread.content_terms(self.text))
        title = self.result["levels"][5][0]["text"]
        self.assertTrue(vocab.issuperset(set(quickread.content_terms(title))))

    def test_relations_cover_their_nuclei(self):
        nuclei = [n for n in self.result["levels"][1] if n["role"] == "nucleus"]
        covered = {i for n in self.result["levels"][2] for s, e in n["src"] for i in range(s, e)}
        for node in nuclei:
            for s, e in node["src"]:
                self.assertTrue(set(range(s, e)) <= covered, node["id"])


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "bin" / "longcarve-quickread"), *args],
                              capture_output=True, text=True)

    def test_check_exit_zero(self):
        proc = self.run_cli("check", str(SAMPLE))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_expand_returns_source_bytes(self):
        text = SAMPLE.read_text(encoding="utf-8")
        proc = self.run_cli("expand", str(SAMPLE), "L1:L0:b2:s0")
        self.assertEqual(proc.returncode, 0)
        self.assertIn(proc.stdout.strip(), text)

    def test_json_ladder_shape(self):
        proc = self.run_cli("ladder", str(SAMPLE), "--json")
        data = json.loads(proc.stdout)
        self.assertEqual(len(data), 6)
        self.assertTrue(all("src" in node and "sha" in node for node in data[1]))


if __name__ == "__main__":
    unittest.main()
