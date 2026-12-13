import csv
import tempfile
import unittest
from pathlib import Path

from notes import COUNTS, METADATA, analyse, clean_note, deduplicate, load_csv


def simulated_input(post_id, likes, *, day=12, source_kind="public_observation", tags=()):
    return dict(platform="test", post_id=post_id, author="fixture", format="image", title="模拟夹具",
                published_at="2026-12-06T08:00:00+08:00", observed_at=f"2026-12-{day:02d}T08:00:00+08:00",
                post_url=f"https://example.com/{post_id}", source_url="https://example.com/source",
                source_kind=source_kind, likes=likes, tags=tags)


class NotesTests(unittest.TestCase):
    def test_csv_preserves_zero_missing_and_uses_newest_observation(self):
        with tempfile.TemporaryDirectory() as location:
            path = Path(location) / "simulated_input.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=[*METADATA, *COUNTS, "tags"])
                writer.writeheader()
                for row in (simulated_input("one", "7", day=11), simulated_input("one", "0"),
                            simulated_input("two", "")):
                    row["tags"] = "结构;结构"
                    writer.writerow(row)
            observations = deduplicate(load_csv(path))
        self.assertEqual([row["likes"] for row in observations], [0, None])
        self.assertEqual(observations[0]["tags"], ["结构"])
        self.assertIn("+00:00", observations[0]["observed_at"])

    def test_cohort_excludes_simulated_rows_and_counts_evidence(self):
        rows = [simulated_input(str(i), amount, tags=["结构"] if i in (3, 4) else ["其他"])
                for i, amount in enumerate((0, 1, 3, 30, 50, None))]
        rows.append(simulated_input("simulated", 9000, source_kind="simulated"))
        result, = analyse([clean_note(row) for row in rows], "likes")
        self.assertEqual((result["sample_size"], result["missing_count"], result["threshold"]), (6, 1, 30))
        self.assertEqual([point["count"] for point in result["high_notes"]], [50, 30])
        self.assertEqual(result["patterns"][0]["tag"], "结构")
        self.assertIn("draft_opening", result["patterns"][0])

    def test_rejects_rounded_counts_and_conflicting_same_time_rows(self):
        with self.assertRaises(ValueError):
            clean_note(simulated_input("one", "1.2万"))
        with self.assertRaises(ValueError):
            deduplicate([clean_note(simulated_input("one", 1)), clean_note(simulated_input("one", 2))])


if __name__ == "__main__":
    unittest.main()
