import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bootstrap


class SharedInstallTests(unittest.TestCase):
    def test_link_reuses_one_install_and_preserves_an_existing_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            installation = parent / "original"
            installation.mkdir()
            skills = parent / "host skills"
            entry = skills / "ltspice-sim-v2"
            occupied = parent / "another host" / entry.name
            occupied.mkdir(parents=True)
            marker = occupied / "keep.txt"
            marker.write_text("existing installation")
            with patch.object(bootstrap, "ROOT", installation):
                bootstrap.link_skill(skills)
                self.assertTrue(entry.samefile(installation))
                bootstrap.link_skill(skills)
                with self.assertRaises(SystemExit):
                    bootstrap.link_skill(occupied.parent)
            self.assertEqual(marker.read_text(), "existing installation")

    def test_check_existing_runtime_with_relative_legacy_weave_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "weave.js").touch()
            config = folder / "local.json"
            config.write_text(json.dumps({
                "python": sys.executable,
                "ltspice": sys.executable,
                "node": sys.executable,
                "weave_dir": ".",
                "output_root": "outputs",
            }))
            with patch.object(bootstrap, "CONFIG_PATH", config):
                bootstrap.check_only()
                config.unlink()
                with self.assertRaises(SystemExit):
                    bootstrap.check_only()
