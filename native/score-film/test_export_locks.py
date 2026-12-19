"""Exercise publication with real Windows handles that deny delete sharing."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import encoder


@skipUnless(os.name == "nt", "requires Windows file sharing semantics")
class ExportLockTest(TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(TemporaryDirectory())) / "01-电吉他.mp4"
        self.scene = SimpleNamespace(cfg={"mix": "mute"})
        self.enterContext(patch.object(encoder, "_SAVE_DELAYS", (0.001,) * 3))
        self.encode = self.enterContext(patch.object(encoder, "encode"))
        self.replace = self.enterContext(patch.object(os, "replace", wraps=os.replace))

    def _check_retry(self, lock_output):
        if lock_output:
            self.out.write_bytes(b"original")

        def completed(scene, temp, wav, progress, log):
            self.assertEqual(temp.suffix, ".part")
            temp.write_bytes(b"complete")
            self.handle = self.enterContext((self.out if lock_output else temp).open("rb"))

        def release_after_failure(fraction, label):
            # Wait for the first actual Windows failure instead of racing a timer.
            if self.replace.called:
                self.handle.close()

        self.encode.side_effect = completed
        encoder.export(self.scene, self.out, release_after_failure)
        self.encode.assert_called_once()
        self.assertGreaterEqual(self.replace.call_count, 2)
        self.assertEqual(self.out.read_bytes(), b"complete")
        self.assertEqual(list(self.out.parent.iterdir()), [self.out])

    def test_temporary_file_in_use(self):
        self._check_retry(lock_output=False)

    def test_existing_destination_in_use(self):
        self._check_retry(lock_output=True)

    def test_locked_destination_keeps_both_versions_and_batch_continues(self):
        self.out.write_bytes(b"old")
        self.scene.cfg.update(mode="single", track=0)
        next_video = self.out.with_name("02-鼓.mp4")
        jobs = [(self.scene, self.out), (self.scene, next_video)]
        self.encode.side_effect = lambda scene, temp, *args: temp.write_bytes(b"new")
        with self.out.open("rb"), self.assertRaises(encoder.VideoSaveError) as caught:
            encoder.export_jobs(jobs, Mock())
        (recovered,) = self.out.parent.glob("01-电吉他-恢复-*.mp4")
        self.assertIn(str(recovered), str(caught.exception))
        self.assertEqual(recovered.read_bytes(), b"new")
        self.assertEqual(self.out.read_bytes(), b"old")
        self.assertEqual(next_video.read_bytes(), b"new")
        self.assertEqual(self.encode.call_count, 2)

    def test_persistent_source_lock_retains_the_completed_file_and_reports_where(self):
        def completed(scene, temp, *args):
            temp.write_bytes(b"finished")
            self.enterContext(temp.open("rb"))

        self.encode.side_effect = completed
        with self.assertRaises(encoder.VideoSaveError) as caught:
            encoder.export(self.scene, self.out, Mock())
        (temp,) = self.out.parent.glob("*.part")
        self.assertIn(str(temp), str(caught.exception))
        self.assertEqual(temp.read_bytes(), b"finished")
        self.assertFalse(self.out.exists())

    def test_cancel_while_waiting_preserves_old_video(self):
        self.out.write_bytes(b"original")

        def cancel(fraction, label):
            if self.replace.called:
                raise InterruptedError()

        self.encode.side_effect = lambda scene, temp, *args: temp.write_bytes(b"complete")
        with self.out.open("rb"), self.assertRaises(InterruptedError):
            encoder.export(self.scene, self.out, cancel)
        self.assertEqual(self.out.read_bytes(), b"original")
        self.assertEqual(list(self.out.parent.iterdir()), [self.out])

    def test_locked_partial_does_not_hide_encoder_error(self):
        def fail(scene, temp, wav, progress, log):
            temp.write_bytes(b"partial")
            self.enterContext(temp.open("rb"))
            raise RuntimeError("encoder failed")

        self.encode.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, "encoder failed"):
            encoder.export(self.scene, self.out, Mock())
        self.assertFalse(self.out.exists())
        self.replace.assert_not_called()
