import subprocess
import unittest
from unittest.mock import patch

import drain


class Firewall:
    def __init__(self, lock_error=False, delete_noop=False):
        self.tables = {"INPUT": [], "DOCKER-USER": []}
        self.lock_error, self.delete_noop = lock_error, delete_noop

    def run(self, argv, **kwargs):
        args = argv[3:]; verb = args[0]
        if self.lock_error and verb == "-S":
            return subprocess.CompletedProcess(argv, 4, b"", b"xtables lock")
        output = []
        if verb == "-S":
            if len(args) == 1:
                output = ["-N " + name for name in self.tables if name.startswith("HT_AI")]
            else:
                output = [" ".join(row) for row in self.tables[args[1]]]
        elif verb == "-N": self.tables[args[1]] = []
        elif verb == "-A": self.tables[args[1]].append(args)
        elif verb == "-I": self.tables[args[1]].insert(0, ["-A", args[1], *args[3:]])
        elif verb == "-D":
            if not self.delete_noop: self.tables[args[1]].remove(["-A", *args[1:]])
        else: raise AssertionError(args)
        return subprocess.CompletedProcess(argv, 0, "\n".join(output).encode(), b"")


class GuardTest(unittest.TestCase):
    def test_idempotent_close_open_preserves_other_firewall_rules(self):
        fw = Firewall(); fw.tables["INPUT"].append(["-A", "INPUT", "-j", "EXISTING"])
        with patch("drain.subprocess.run", side_effect=fw.run):
            drain.main("close", "10.0.1.100", "8003")
            drain.main("close", "10.0.1.100", "8003")
            drain.main("open", "10.0.1.100", "8003")
            drain.main("open", "10.0.1.100", "8003")
        self.assertEqual(fw.tables["HT_AI_REL_8003"], [])
        self.assertIn(["-A", "INPUT", "-j", "EXISTING"], fw.tables["INPUT"])

    def test_inspection_lock_failure_is_not_absence(self):
        fw = Firewall(lock_error=True)
        with patch("drain.subprocess.run", side_effect=fw.run), self.assertRaises(RuntimeError):
            drain.main("open", "10.0.1.100", "8003")

    def test_deletion_must_be_verified(self):
        fw = Firewall(delete_noop=True)
        with patch("drain.subprocess.run", side_effect=fw.run):
            drain.main("close", "10.0.1.100", "8003")
            with self.assertRaisesRegex(RuntimeError, "GUARD_NOT_REMOVED"):
                drain.main("open", "10.0.1.100", "8003")

    def test_unrecognized_chain_contents_not_deleted(self):
        fw = Firewall(); fw.tables["HT_AI_REL_8003"] = [["-A", "HT_AI_REL_8003", "-j", "DROP"]]
        with patch("drain.subprocess.run", side_effect=fw.run), self.assertRaises(RuntimeError):
            drain.main("open", "10.0.1.100", "8003")
        self.assertTrue(fw.tables["HT_AI_REL_8003"])


if __name__ == "__main__":
    unittest.main()
