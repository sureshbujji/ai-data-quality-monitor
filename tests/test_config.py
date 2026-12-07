"""Tests for config.py."""

import json
import os
import tempfile
import unittest
from unittest import mock

from dataquality.config import Config


class TestConfigDefaults(unittest.TestCase):
    def test_defaults(self):
        cfg = Config()
        self.assertEqual(cfg.data_dir, "dataquality-data")
        self.assertEqual(cfg.freshness_max_age_seconds, 86400.0)
        self.assertEqual(cfg.anomaly_z_threshold, 3.0)
        self.assertEqual(cfg.anomaly_min_history, 7)
        self.assertEqual(cfg.alert_cooldown_seconds, 3600.0)
        self.assertEqual(cfg.api_host, "127.0.0.1")
        self.assertEqual(cfg.api_port, 8766)

    def test_state_and_audit_paths_derive_from_data_dir(self):
        cfg = Config(data_dir="/tmp/dq")
        self.assertEqual(cfg.state_path, "/tmp/dq/state.json")
        self.assertEqual(cfg.audit_path, "/tmp/dq/audit.jsonl")

    def test_to_dict_round_trip(self):
        cfg = Config(data_dir="/tmp/x", anomaly_z_threshold=2.5)
        data = cfg.to_dict()
        self.assertEqual(data["data_dir"], "/tmp/x")
        self.assertEqual(data["anomaly_z_threshold"], 2.5)
        self.assertEqual(Config(**data).anomaly_z_threshold, 2.5)


class TestConfigFromFile(unittest.TestCase):
    def test_from_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.json")
            with open(path, "w") as fh:
                json.dump({"data_dir": "/tmp/fromfile",
                           "anomaly_min_history": 5}, fh)
            cfg = Config.from_file(path)
            self.assertEqual(cfg.data_dir, "/tmp/fromfile")
            self.assertEqual(cfg.anomaly_min_history, 5)
            self.assertEqual(cfg.anomaly_z_threshold, 3.0)

    def test_from_file_rejects_unknown_keys(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.json")
            with open(path, "w") as fh:
                json.dump({"bogus_key": 1}, fh)
            with self.assertRaises(ValueError):
                Config.from_file(path)

    def test_from_file_rejects_non_object(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "config.json")
            with open(path, "w") as fh:
                json.dump([1, 2, 3], fh)
            with self.assertRaises(ValueError):
                Config.from_file(path)


class TestConfigFromEnv(unittest.TestCase):
    def test_env_overrides_defaults(self):
        env = {"AI_DATA_QUALITY_DATA_DIR": "/tmp/envdir",
               "AI_DATA_QUALITY_ANOMALY_Z_THRESHOLD": "2.0",
               "AI_DATA_QUALITY_ANOMALY_MIN_HISTORY": "4",
               "AI_DATA_QUALITY_API_PORT": "9999"}
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = Config.from_env()
        self.assertEqual(cfg.data_dir, "/tmp/envdir")
        self.assertEqual(cfg.anomaly_z_threshold, 2.0)
        self.assertEqual(cfg.anomaly_min_history, 4)
        self.assertEqual(cfg.api_port, 9999)

    def test_kwargs_win_over_env(self):
        env = {"AI_DATA_QUALITY_DATA_DIR": "/tmp/envdir",
               "AI_DATA_QUALITY_ANOMALY_Z_THRESHOLD": "2.0"}
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = Config.from_env(overrides={"data_dir": "/tmp/kwarg",
                                             "anomaly_z_threshold": 5.0})
        self.assertEqual(cfg.data_dir, "/tmp/kwarg")
        self.assertEqual(cfg.anomaly_z_threshold, 5.0)

    def test_env_ignores_unrelated_vars(self):
        env = {"AI_DATA_QUALITY_NOT_A_SETTING": "x",
               "SOME_OTHER_VAR": "y"}
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = Config.from_env()
        self.assertEqual(cfg.data_dir, "dataquality-data")

    def test_env_overrides_rejects_unknown_key(self):
        with self.assertRaises(ValueError):
            Config.from_env(overrides={"nope": 1})

    def test_env_none_override_keeps_value(self):
        cfg = Config.from_env(overrides={"data_dir": None})
        self.assertEqual(cfg.data_dir, "dataquality-data")


if __name__ == "__main__":
    unittest.main()
