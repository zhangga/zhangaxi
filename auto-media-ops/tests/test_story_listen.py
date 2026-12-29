"""Use opaque PCM fixtures and a temporary staging tree, never a real job or model."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_listen as listen
import story_review


def pcm(samples):
    # Boundary markers distinguish truncation, reordering and accidental padding.
    data = bytearray(samples * 2)
    for index in range(0, samples, listen.SEGMENT):
        data[2 * index] = 1 + index // listen.SEGMENT
    data[-1] = 77
    return bytes(data)


class ListeningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.rev = self.root / "cut-01"
        self.stage = self.rev / "deliverables-staging"
        self.folder = self.root / "listening"
        self.folder.mkdir()
        self.mixes = {"18": pcm(2 * listen.SEGMENT), "24.5": pcm(588001)}
        for length in self.mixes:
            for dest in ("videos", "videos/mobile-feishu", "subtitles"):
                path = self.stage / dest / ("EP10-" + length + ("s.srt" if dest == "subtitles" else "s.mp4"))
                path.parent.mkdir(parents=True, exist_ok=True)
                if dest == "subtitles":
                    path.write_text("1\n00:00:02,100 --> 00:00:04,000\nShe can’t reach it!\n她够不着！\n"
                                    "\n2\n00:00:06,000 --> 00:00:07,800\nUp goes the water!\n水升高了！\n")
                else:
                    path.write_bytes(b"placeholder")
        self.files = story_review.inventory(self.stage)

    def prepare(self, attempt=0):
        def decode(path, duration):
            self.assertEqual(path.parent, self.stage / "videos")
            return self.mixes[f"{duration:g}"]
        with patch.object(listen, "_decode", side_effect=decode):
            return listen.prepare(self.rev, self.files, self.folder, attempt)

    def test_ep11_only_segments_short(self):
        for path in list(self.stage.rglob("EP10-*")):
            if "24.5" in path.name:
                path.unlink()
            else:
                path.rename(path.with_name(path.name.replace("EP10", "EP11")))
        self.files = story_review.inventory(self.stage)
        parts, _ = self.prepare()
        self.assertEqual([p["file"] for p in parts], ["short-001.wav", "short-002.wav"])
        self.assertEqual(parts[-1]["end"], 2 * listen.SEGMENT)

    def test_exact_coverage_even_at_boundary_and_for_final_partial_sample(self):
        parts, probe = self.prepare()
        self.assertEqual(len(probe.pcm), 2 * 72000)
        self.assertEqual(len(parts), 5)
        for cut, original in zip(("short", "long"), self.mixes.values()):
            rebuilt = bytearray()
            for part in parts:
                if not part["file"].startswith(cut):
                    continue
                with wave.open(str(self.folder / part["file"]), "rb") as src:
                    self.assertEqual((src.getframerate(), src.getnchannels(), src.getsampwidth()), (24000, 1, 2))
                    self.assertEqual(part["start"], len(rebuilt) // 2)
                    self.assertLessEqual(src.getnframes(), 9 * 24000)
                    data = src.readframes(src.getnframes())
                self.assertEqual(part["sha256"], hashlib.sha256(data).hexdigest())
                rebuilt += data
                self.assertEqual(part["end"], len(rebuilt) // 2)
            self.assertEqual(rebuilt, original)
        self.assertEqual(story_review.inventory(self.stage), self.files)

    def test_verifies_unmodified_copies_and_picks_a_different_line_on_retry(self):
        _, initial = self.prepare()
        parts, retry = self.prepare(attempt=1)
        self.assertNotEqual(initial.words, retry.words)
        listen.verify_copies(self.folder, parts)
        path = self.folder / parts[0]["file"]
        original = path.read_bytes()
        path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "内容已改变"):
            listen.verify_copies(self.folder, parts)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "缺失"):
            listen.verify_copies(self.folder, parts)

    def test_probe_is_blind_and_checks_actual_ordered_words_and_heard_flag(self):
        _, challenge = self.prepare()
        cases = [("Oh, she can't reach it!", True, True), ("She can't reach", True, False),
                 ("she cannot guess it", True, False), ("she can't reach it", False, False),
                 ("she can't reach it now", True, True), ("", True, False)]
        for answer, heard, expected in cases:
            def observe(role, cwd, prompt, **kw):
                self.assertEqual(role, "audio_probe")
                self.assertEqual([p.name for p in cwd.iterdir()], ["probe.wav"])
                self.assertNotIn("reach", prompt)
                self.assertNotIn(str(self.rev), prompt)
                with wave.open(str(cwd / "probe.wav"), "rb") as audio:
                    self.assertEqual(audio.readframes(72000), challenge.pcm)
                return dict(heard=heard, transcript=answer, detail="test")

            with self.subTest(answer=answer), patch.object(listen.codex, "run", side_effect=observe) as run:
                result = listen.probe(challenge)
                self.assertEqual(result["heard"] and result["matched"], expected)
                self.assertFalse(run.call_args.args[1].exists())

    def test_decoder_rejects_empty_odd_or_short_output_and_bad_binary(self):
        binary = self.root / "ffmpeg"
        binary.write_bytes(b"test tool")
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        with patch.object(listen, "RUNTIME", self.root), patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "校验"):
                listen._decode(self.root / "film.mp4", 18)
            run.assert_not_called()
            with patch.object(listen, "FFMPEG_SHA", digest):
                for bad in (b"", b"\0", pcm(5 * 24000), pcm(20 * 24000), pcm(18 * 24000) + b"a"):
                    run.return_value.stdout = bad
                    with self.assertRaisesRegex(ValueError, "时长"):
                        listen._decode(self.root / "film.mp4", 18)
                run.return_value.stdout = self.mixes["18"]
                self.assertEqual(listen._decode(self.root / "film.mp4", 18), self.mixes["18"])
                argv = run.call_args.args[0]
                self.assertEqual(argv[argv.index("-protocol_whitelist") + 1], "file")
                self.assertEqual(argv[argv.index("-map") + 1], "0:a:0")
                self.assertEqual(argv[argv.index("-ar") + 1], "24000")
                self.assertEqual(argv[argv.index("-ac") + 1], "1")
                self.assertTrue(run.call_args.kwargs["check"])

    def test_rejects_wrong_order_empty_notes_duplicates_and_partial_coverage(self):
        parts, _ = self.prepare()
        valid = [part["file"] + "|清楚的对白和轻音乐" for part in parts]
        self.assertTrue(listen.complete(parts, valid))
        for notes in (None, [], valid[1:], valid + valid[-1:], valid[::-1], valid[:-1] + valid[:1],
                      valid[:-1] + [parts[-1]["file"] + "|  "], ["听完了"] * len(parts)):
            self.assertFalse(listen.complete(parts, notes))

    def test_probe_supports_agy_backend_and_blocks_non_audio_models(self):
        _, challenge = self.prepare()

        def observe(role, cwd, prompt, **kw):
            self.assertEqual(role, "audio_probe")
            self.assertEqual(kw["backend"], "agy")
            self.assertEqual(kw["model"], "gemini-4-neon-xhigh")
            self.assertIn("read_file", prompt)
            self.assertNotIn("reach", prompt)
            self.assertNotIn(str(self.rev), prompt)
            return dict(heard=True, transcript="She can't reach it.", detail="agy ok")

        with patch.object(listen.codex, "run", side_effect=observe):
            result = listen.probe(challenge, backend="agy")
            self.assertTrue(result["heard"] and result["matched"])

        with self.assertRaises(ValueError):
            listen.probe(challenge, backend="agy", model="claude-opus-5-5-high")
        with self.assertRaises(ValueError):
            listen.probe(challenge, backend="codex", model="gpt-6.2-sol")


if __name__ == "__main__":
    unittest.main()
