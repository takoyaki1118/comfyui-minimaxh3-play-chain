import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compiler as C  # noqa: E402


def gen(bundle, **kw):
    return C.generate(bundle, C.PlayRequest(**kw))


class LibraryTest(unittest.TestCase):
    def test_library_valid(self):
        lib = C.load_library()
        self.assertGreaterEqual(len(lib["plays"]), 10)
        for play in lib["plays"]:
            self.assertEqual(len(play["stages"]), 3)
            # nobody climaxes in stage 1/2 library text contract is in
            # compiler continuity text; stage 3 must contain a finish.
            self.assertTrue(play["stages"][2]["action"])

    def test_choices(self):
        choices = C.play_choices(C.load_library())
        self.assertTrue(all(" | " in c for c in choices))


class FormatTest(unittest.TestCase):
    def test_t2va_no_refs(self):
        prompt, dialogue, status, play_id, stage = gen(C.make_bundle(), stage=2)
        self.assertTrue(prompt.startswith("integrated_multimodal_description:"))
        self.assertIn("overall_soundscape:", prompt)
        self.assertIn("non_diegetic_music: N/A", prompt)
        self.assertNotIn("<Subject 1>", prompt)
        self.assertIn("<d>[Japanese] ", prompt)
        self.assertIn("T2VA", status)

    def test_ref2va_char_and_frame_numbering(self):
        b = C.make_bundle(
            char=C.CharRef(images=["c1", "c2"]),
            frame=C.FrameRef(images=["f1"]),
            audio=C.AudioRef(audios=["a1"]),
            stage=2,
        )
        self.assertEqual(b.pins()["character_1"][1], "<Picture 1>")
        self.assertEqual(b.pins()["character_2"][1], "<Picture 2>")
        self.assertEqual(b.pins()["frame"][1], "<Picture 3>")
        self.assertEqual(b.pins()["audio"][1], "<Audio 1>")
        prompt, *_ = gen(b, stage=2)
        sections = ["subject_definitions:", "summary:", "retention_analysis:",
                    "detailed_description:", "overall_soundscape:",
                    "non_diegetic_music:"]
        positions = [prompt.index(s) for s in sections]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("<Picture 3> is the first frame of [Shot 1]", prompt)
        self.assertIn("<Subject 1> (S1)", prompt)

    def test_frame_only_subject_from_frame(self):
        b = C.make_bundle(frame=C.FrameRef(images=["f"]), stage=3)
        prompt, *_ = gen(b, stage=3)
        self.assertIn("<Subject 1> is the adult woman in <Picture 1>", prompt)

    def test_stage2_without_frame_warns(self):
        b = C.make_bundle(char=C.CharRef(images=["c"]), stage=2)
        _, _, status, *_ = gen(b, stage=2)
        self.assertTrue(status.startswith("WARN"))
        self.assertIn("最終フレーム", status)

    def test_audio_without_visual_is_error(self):
        b = C.make_bundle(audio=C.AudioRef(audios=["a"]))
        with self.assertRaises(ValueError):
            gen(b)


class SelectionTest(unittest.TestCase):
    def test_random_play_same_across_stages(self):
        ids = [gen(C.make_bundle(), stage=s, play_mode="random", seed=42)[3]
               for s in (1, 2, 3)]
        self.assertEqual(len(set(ids)), 1)

    def test_seed_reproducible(self):
        a = gen(C.make_bundle(), stage=2, play_mode="random", seed=7)
        b = gen(C.make_bundle(), stage=2, play_mode="random", seed=7)
        self.assertEqual(a, b)

    def test_category_filter(self):
        lib = C.load_library()
        cats = {p["id"]: p["category"] for p in lib["plays"]}
        for seed in range(20):
            pid = gen(C.make_bundle(), stage=1, play_mode="random",
                      category="oral", seed=seed)[3]
            self.assertEqual(cats[pid], "oral")

    def test_wildcard_extra(self):
        prompt, *_ = gen(C.make_bundle(), stage=1, seed=3,
                         extra_text="She {smiles|laughs softly} at him")
        self.assertNotIn("{", prompt.split("overall_soundscape")[0]
                         .replace("<d>", "").replace("</d>", "")
                         .replace("{subject}", ""))
        self.assertTrue("smiles" in prompt or "laughs softly" in prompt)

    def test_custom_dialogue_cleaned(self):
        prompt, dialogue, *_ = gen(
            C.make_bundle(), stage=3, dialogue_mode="custom",
            custom_dialogue="<d>[Japanese] あんっ♡ イく……！</d>")
        self.assertIn("<d>[Japanese] あんっ イく……！</d>", prompt)
        self.assertNotIn("♡", prompt)

    def test_dialogue_none(self):
        prompt, dialogue, *_ = gen(C.make_bundle(), stage=1, dialogue_mode="none")
        self.assertNotIn("<d>", prompt)
        self.assertEqual(dialogue, "")

    def test_partner_dialogue_s2(self):
        prompt, *_ = gen(C.make_bundle(frame=C.FrameRef(images=["f"])),
                         stage=3, play_choice="missionary_romantic")
        self.assertIn("(S2)", prompt)


if __name__ == "__main__":
    unittest.main()
