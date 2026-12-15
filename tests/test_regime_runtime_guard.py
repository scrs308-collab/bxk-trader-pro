"""Ensure default Railway startup cannot accidentally start trading/migrations."""
import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

class RuntimeGuardTest(unittest.TestCase):
    def modules(self):
        with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
            return importlib.import_module("start_runtime"), importlib.import_module("prepare_runtime")

    def test_regime_launch_and_no_migration(self):
        start, prep = self.modules()
        env = dict(start.REGIME_IDS, RAILWAY_ENVIRONMENT_NAME="staging",
                   BXK_REGIME_ISOLATED_STAGING="true", BXK_PREVIEW_MODE="true",
                   BXK_LIVE_TRADING_ENABLED="false")
        with patch.dict(os.environ, env, clear=True), patch.object(start.os,"execv") as execute, patch.object(prep.subprocess,"run") as run:
            start.main()
            self.assertIn("regime_preview:app", execute.call_args.args[1])
            prep.main()
            run.assert_not_called()
        for key in env:
            with patch.dict(os.environ, {**env,key:"wrong"}, clear=True), patch.object(start.os,"execv") as execute, patch.object(prep.subprocess,"run") as run:
                with self.assertRaises(RuntimeError):
                    start.main()
                with self.assertRaises(RuntimeError):
                    prep.main()
                execute.assert_not_called()
                run.assert_not_called()

    def test_normal_runtime_paths_unchanged(self):
        start, prep = self.modules()
        for env, target, expected_calls in [({}, "server:app", 2), ({"BXK_ISOLATED_STAGING":"true","BXK_PREVIEW_MODE":"true","BXK_LIVE_TRADING_ENABLED":"false"}, "staging_preview:app", 1)]:
            with patch.dict(os.environ, env, clear=True), patch.object(start.os,"execv") as execute, patch.object(prep.subprocess,"run") as run:
                start.main()
                self.assertIn(target, execute.call_args.args[1])
                prep.main()
                self.assertEqual(run.call_count,expected_calls)
