"""Test the playback gate on tiny fixtures without launching Chrome."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_playback as player


def record(seconds):
    return dict(duration=seconds, elapsed=seconds + 0.1, rate=1, frames=seconds * 30,
                decoded=seconds * 30, dropped=0, stalls=0, waiting=0, rateChanges=0, audioBytes=200)


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.rev = Path(root.name) / "video/review/cut-01"
        self.folder = self.rev / "deliverables-staging/videos"
        self.folder.mkdir(parents=True)
        self.short = self.folder / "EP10-48s-精华.mp4"
        self.long = self.folder / "EP10-100s-长版.mp4"
        self.short.write_bytes(b"short")
        self.long.write_bytes(b"long")

    @staticmethod
    def metadata(file):
        return (48, 1440) if file.name == "short.mp4" else (100, 3000)

    def test_ep11_only_plays_short_and_ep10_still_requires_long(self):
        self.long.unlink()
        with self.assertRaises(ValueError):
            player.playback(self.rev)
        short = self.short.rename(self.folder / "EP11-48s-精华.mp4")
        with patch.object(player, "_metadata", return_value=(48, 1440)), patch.object(
                player, "_watch", return_value=[record(48)]) as watch:
            report = player.playback(self.rev)
            self.assertEqual(watch.call_args.args[2], ("short.mp4",))
            files = {"videos/" + short.name: hashlib.sha256(b"short").hexdigest()}
            self.assertTrue(player.reusable(self.rev, files, report))

    def test_collects_exact_bytes_without_writing_to_review(self):
        def observe(temp, timeout, files):
            self.assertEqual((temp / "short.mp4").read_bytes(), b"short")
            self.assertEqual((temp / "long.mp4").read_bytes(), b"long")
            self.assertGreater(timeout, 100)
            return [record(48), record(100)]

        with patch.object(player, "_metadata", self.metadata), patch.object(player, "_watch", observe):
            result = player.playback(self.rev)
        self.assertTrue(json.loads(json.dumps(result))["ok"])
        self.assertEqual(result["revision"], "cut-01")
        self.assertEqual(result["cuts"]["videos/" + self.long.name]["sha256"],
                         hashlib.sha256(b"long").hexdigest())
        self.assertEqual(list(self.rev.iterdir()), [self.folder.parent])

    def test_rejects_change_while_playing(self):
        def swap(temp, timeout, files):
            self.short.write_bytes(b"replacement")
            return [record(48), record(100)]

        with patch.object(player, "_metadata", self.metadata), patch.object(player, "_watch", swap), \
                self.assertRaisesRegex(ValueError, "文件发生变化"):
            player.playback(self.rev)

    def test_reuse_requires_same_hd_pair_revision_complete_measurements_and_streams(self):
        with patch.object(player, "_metadata", self.metadata), patch.object(
                player, "_watch", return_value=[record(48), record(100)]):
            played = player.playback(self.rev)
        files = {k: v["sha256"] for k, v in played["cuts"].items()}
        key = "videos/" + self.short.name
        with patch.object(player, "_metadata", side_effect=lambda p: self.metadata(
                self.folder / ("short.mp4" if p == self.short else "long.mp4"))):
            self.assertTrue(player.reusable(self.rev, files, played))
            self.assertFalse(player.reusable(self.rev, {**files, key: "changed"}, played))
            for bad in (dict(played, ok=False), dict(played, revision="cut-02"), dict(played, player=None),
                        dict(played, cuts={}), dict(played, cuts={**played["cuts"], key: {"sha256": files[key]}})):
                self.assertFalse(player.reusable(self.rev, files, bad))
            for changes in (dict(duration=49), dict(dropped=1), dict(audioBytes=0), dict(decoded=2), dict(rate=2)):
                bad = {**played["cuts"], key: dict(played["cuts"][key], **changes)}
                self.assertFalse(player.reusable(self.rev, files, dict(played, cuts=bad)))
        with patch.object(player, "_metadata", return_value=(48, 1600)):
            self.assertFalse(player.reusable(self.rev, files, played))

    def test_retry_only_the_stuttered_file_and_keep_first_evidence(self):
        key = "videos/" + self.short.name
        for field in ("dropped", "waiting", "stalls"):
            attempts = [[{**record(48), field: 2}, record(100)], [record(48)]]
            with self.subTest(field=field), patch.object(player, "_metadata", self.metadata), \
                    patch.object(player, "_watch", side_effect=attempts) as watch:
                result = player.playback(self.rev)
                self.assertEqual(watch.call_count, 2)
                self.assertEqual(watch.call_args.args[2], ("short.mp4",))
                self.assertEqual(result["retried"][key][field], 2)
                self.assertEqual(result["retried"][key]["sha256"], result["cuts"][key]["sha256"])
                self.assertEqual(result["cuts"][key][field], 0)
                self.assertEqual(len(result["cuts"]), 2)

    def test_two_failed_cuts_play_individually_once(self):
        attempts = [[dict(record(48), dropped=1), dict(record(100), stalls=1, elapsed=105)],
                    [record(48)], [record(100)]]
        with patch.object(player, "_metadata", self.metadata), \
                patch.object(player, "_watch", side_effect=attempts) as watch:
            result = player.playback(self.rev)
        self.assertEqual([call.args[2] for call in watch.call_args_list[1:]], [("short.mp4",), ("long.mp4",)])
        self.assertEqual(len(result["retried"]), 2)
        self.assertTrue(result["ok"])

    def test_retry_must_fully_pass_and_may_not_loop(self):
        for last in ([dict(record(100), dropped=1)], [dict(record(100), elapsed=108)],
                     [dict(record(100), decoded=1)], ValueError("超时")):
            attempts = [[record(48), dict(record(100), waiting=4)], last]
            with self.subTest(last=last), patch.object(player, "_metadata", self.metadata), \
                    patch.object(player, "_watch", side_effect=attempts) as watch, \
                    self.assertRaises(player.PlaybackRetryFailed) as caught:
                player.playback(self.rev)
            self.assertEqual(watch.call_count, 2)
            self.assertEqual(caught.exception.first["videos/" + self.long.name]["waiting"], 4)
            self.assertIn("重播未通过", str(caught.exception))

    def test_hard_failure_prevents_all_retries(self):
        for bad in (dict(audioBytes=0), dict(rate=2), dict(decoded=100), dict(duration=150),
                    dict(frames=None), dict(waiting=-1)):
            with self.subTest(bad=bad), patch.object(player, "_metadata", self.metadata), \
                    patch.object(player, "_watch", return_value=[
                        dict(record(48), dropped=2), {**record(100), **bad, "dropped": 1}
                    ]) as watch, self.assertRaises(ValueError):
                player.playback(self.rev)
            self.assertEqual(watch.call_count, 1)

    def test_changed_original_on_retry_stops_before_second_cut(self):
        def run(temp, timeout, files=player.FILES):
            if files == player.FILES:
                return [dict(record(48), waiting=1), dict(record(100), dropped=1)]
            self.long.write_bytes(b"replaced")
            return [record(48)]
        with patch.object(player, "_metadata", self.metadata), \
                patch.object(player, "_watch", side_effect=run) as watch, \
                self.assertRaisesRegex(ValueError, "文件发生变化"):
            player.playback(self.rev)
        self.assertEqual(watch.call_count, 2)

    def test_timeout_is_bounded_and_stops_only_the_isolated_process_group(self):
        with patch.object(player.subprocess, "Popen") as popen, patch.object(player.os, "killpg") as killpg:
            proc = popen.return_value.__enter__.return_value
            proc.pid = 12345
            proc.communicate.side_effect = [subprocess.TimeoutExpired("test", 3600), ("", "")]
            with self.assertRaisesRegex(ValueError, "超时"):
                player._watch(self.rev, 1_000_000, ("long.mp4",))
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
            self.assertEqual(popen.call_args.args[0][-1], "long.mp4")
            self.assertEqual([c.kwargs["timeout"] for c in proc.communicate.call_args_list], [3600, 5])
            killpg.assert_called_once_with(proc.pid, player.signal.SIGKILL)

    def test_no_partial_or_stalled_results(self):
        for fields in ({"elapsed": 40}, {"elapsed": float("nan")}, {"rate": 2}, {"stalls": 1},
                       {"waiting": 1}, {"dropped": 1}, {"frames": 1400}, {"decoded": 1000},
                       {"audioBytes": 0}, {"duration": 51}, {"rateChanges": 1}, {"decoded": None}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                player._verify("sample", {**record(48), **fields}, 48, 1440)

    def test_no_symlinks_or_mixed_episodes(self):
        other = self.long.rename(self.folder / "EP98-100s-长版.mp4")
        with self.assertRaisesRegex(ValueError, "同一集"):
            player.playback(self.rev)
        other.unlink()
        self.long.symlink_to(self.short)
        with self.assertRaisesRegex(ValueError, "独立"):
            player.playback(self.rev)

    def test_probe_rejects_missing_audio_and_wrong_size(self):
        for streams in ([{"codec_type": "video"}],
                        [{"codec_type": "video", "width": 720, "height": 1280,
                          "duration": 48, "nb_frames": 1440}, {"codec_type": "audio", "duration": 48}]):
            with patch.object(player.subprocess, "run") as run, self.assertRaisesRegex(ValueError, "高清"):
                run.return_value.stdout = json.dumps({"streams": streams})
                player._metadata(self.short)
