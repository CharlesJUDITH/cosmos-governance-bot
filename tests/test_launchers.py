import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class LaunchersTest(unittest.TestCase):
    """The root scripts are what cron jobs, Docker and MCP clients run, from any directory."""

    def run_script(self, name, *args):
        with tempfile.TemporaryDirectory() as directory:
            return subprocess.run([sys.executable, os.path.join(ROOT, name), *args], cwd=directory,
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)

    def test_bot_and_api(self):
        for name, option in (("app.py", "--telegram"), ("api.py", "--port")):
            with self.subTest(name=name):
                result = self.run_script(name, "--help")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"usage: {name}", result.stdout)
                self.assertIn(option, result.stdout)

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "requirements-mcp.txt is not installed")
    def test_mcp_server(self):
        result = self.run_script("mcp_server.py")  # Stops when its input is closed
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)


if __name__ == "__main__":
    unittest.main()
