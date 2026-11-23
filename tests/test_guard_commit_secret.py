"""The commit-secret guard judges the git add/commit command's own arguments,
not the whole line (A-12)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import policy  # noqa: E402

REASON = "committing a secret or environment file"


class SecretFilesStillBlocked(unittest.TestCase):
    def test_secret_arguments_are_denied(self):
        for cmd in ("git add .env",
                    'git add "config/.env.local"',
                    "git add -f secrets.yaml",
                    "git commit -am wip id_rsa",
                    "cd app && git add .env",
                    "git add creds/credentials.json",
                    "git commit -m wip .env",
                    "GIT_AUTHOR_NAME=x git add .env",
                    'GIT_AUTHOR_NAME="a b" git add .env',
                    "git commit -m wip; git add server.pem",
                    "git commit -F msg.txt .env",
                    "if true; then git add .env; fi",
                    "(git add .env)"):
            reason = policy.check_command(cmd)
            self.assertIsNotNone(reason, cmd)
            self.assertIn(REASON, reason, cmd)

    def test_secret_after_a_message_is_still_seen(self):
        for cmd in ('git commit -m "wip" .env',
                    "git commit --message=wip .env",
                    "git commit --message wip -- .env"):
            self.assertIsNotNone(policy.check_command(cmd), cmd)


class OtherTextOnTheLineIsAllowed(unittest.TestCase):
    def test_not_the_git_commands_arguments(self):
        for cmd in ("git commit -m wip; echo X > .env",
                    'git commit -m "document .env setup"',
                    "git commit -m 'rotate id_rsa and credentials.json'",
                    "git commit --message='fix .env loading'",
                    "git commit -am 'update .env docs'",
                    "git add README.md && cp .env.example .env.local",
                    "git commit -F msg.txt",
                    "git commit -F .env.msg"):
            self.assertIsNone(policy.check_command(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
