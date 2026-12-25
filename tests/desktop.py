"""Cross-platform tests with temporary state, synthetic fixtures and no user login."""

import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cli
import desktop as ui
import resources_local as assets
from sjtu_canvas.extract import line_layout, ocr_image
from common import WIN


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ui.application()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        for mod in [cli, ui]:
            binding = patch.object(mod, "STATE", self.state)
            binding.start()
            self.addCleanup(binding.stop)
        self.win = ui.Window()
        self.addCleanup(self.win.close)

    def wait(self):
        start = time.monotonic()
        while self.win.active:
            self.app.processEvents()
            if time.monotonic() - start > 20:
                self.fail("GUI task did not stop")
            time.sleep(0.01)
        self.app.processEvents()

    def test_navigation(self):
        for i, b in enumerate(self.win.nav):
            b.click()
            self.assertEqual(self.win.stack.currentIndex(), i)
        self.assertFalse(self.win.toggle.isEnabled())
        self.assertFalse(self.win.reminders.isChecked())
        self.assertFalse(self.win.updates.isChecked())
        self.win.reminders.click()
        self.assertTrue((self.state / "reminders").is_file())
        self.win.reminders.click()
        self.assertFalse((self.state / "reminders").exists())

    def test_per_site_expiry(self):
        rows = {key: "授权有效" for key in ui.SITES}
        with (
            patch.object(ui, "statuses", return_value=rows),
            patch.object(self.win, "notify") as msg,
        ):
            self.win.verify()
            self.wait()
            self.assertEqual(self.win.tags["jw"].text(), "授权有效")
            rows["jw"] = "需登录"
            rows["canvas"] = "待复查"
            self.win.verify()
            self.wait()
            msg.assert_called_once()
            self.assertIn("教务网", msg.call_args.args[0])
            self.assertNotIn("Canvas", msg.call_args.args[0])

    def test_browser_login_flow(self):
        with patch.object(cli, "authorize", return_value=True) as auth:
            self.win.login("both")
            self.wait()
            auth.assert_called_once_with("both", False)
            self.assertEqual(self.win.tags["canvas"].text(), "授权有效")

    def test_failure_no_details(self):
        with patch.object(ui, "statuses", side_effect=ValueError("private fixture")):
            self.win.verify()
            self.wait()
            self.assertNotIn("private fixture", self.win.notice.text())
            self.assertTrue(self.win.stack.isEnabled())

    def test_process_and_close(self):
        proc = MagicMock()
        proc.poll.return_value = None
        with patch.object(cli, "tunnel", return_value=proc):
            self.win.toggle_tunnel()
            self.wait()
            self.assertIn("进程运行中", self.win.state.text())
            self.win.stop()
            proc.terminate.assert_called_once()

    def test_release_comparison(self):
        with patch.object(ui, "urlopen") as url:
            reply = url.return_value.__enter__.return_value
            reply.read.return_value = b'{"tag_name":"v0.10.0"}'
            self.assertEqual(ui.check_update(), "v0.10.0")
            reply.read.return_value = b'{"tag_name":"v0.1.0"}'
            self.assertEqual(ui.check_update(), "")
            reply.read.return_value = b'{"tag_name":"file:///fake"}'
            with self.assertRaises(ValueError):
                ui.check_update()


class Helpers(unittest.TestCase):
    def test_layout(self):
        im = Image.new("L", (620, 300), 255)
        d = ImageDraw.Draw(im)
        d.rectangle((20, 25, 600, 52), fill=0)
        self.assertTrue(line_layout(im))
        d.rectangle((20, 90, 600, 120), fill=0)
        self.assertFalse(line_layout(im))
        self.assertFalse(line_layout(Image.new("L", (400, 400), 255)))

    def test_ocr(self):
        self.assertTrue(assets.ocr_ok())
        im = Image.new("RGB", (640, 110), "white")
        ImageDraw.Draw(im).text(
            (20, 12), "TEST 2026", fill="black", font=ImageFont.load_default(size=64)
        )
        self.assertIn("2026", ocr_image(im))

    def test_asset_integrity(self):
        with patch.object(assets, "urlopen") as u:
            u.return_value.__enter__.return_value.read.return_value = b"bad data"
            with self.assertRaises(ValueError):
                assets.checked("fixture", "0" * 64)

    def test_tunnel_profile(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cli, "STATE", Path(tmp)),
            patch.object(cli, "secret") as secret,
            patch.object(cli, "tunnel_binary", return_value="test"),
            patch("subprocess.run") as run,
        ):
            key = "sk-" + "fixture"
            cli.tunnel(True, ("tunnel_" + "1" * 32, key))
            self.assertNotIn(key, str(run.call_args))
            secret.assert_called_once_with("tunnel-runtime", key)
            self.assertIn("127.0.0.1:0", run.call_args.args[0])

    @unittest.skipUnless(WIN, "native Windows only")
    def test_user_protection(self):
        from common import protect, unprotect

        encrypted = protect(b"fixture")
        self.assertNotEqual(encrypted, b"fixture")
        self.assertEqual(unprotect(encrypted), b"fixture")

    @unittest.skipUnless(
        os.environ.get("SJTU_TEST_TUNNEL") == "1", "online download opt-in"
    )
    def test_actual_client_init(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(cli, "STATE", Path(tmp)),
            patch.object(cli, "secret"),
        ):
            assets.install_tunnel()
            self.assertTrue(cli.tunnel(True, ("tunnel_" + "1" * 32, "sk-" + "fixture")))
            self.assertNotIn(
                "sk-" + "fixture",
                (Path(tmp) / "gateway.yaml").read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
