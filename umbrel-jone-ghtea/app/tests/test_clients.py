import unittest

import support
from ghtea_clients import ApiError, GitHubClient, GiteaClient


class TestGitHubClient(unittest.TestCase):
    def setUp(self):
        def user(record):
            if record["headers"].get("Authorization") == "Bearer good-token":
                return 200, {"login": "jone"}
            return 401, {"message": "Bad credentials"}

        def repos(record):
            page = int(record["query"].get("page", ["1"])[0])
            total = 102
            start = (page - 1) * 100
            items = [
                {
                    "full_name": f"jone/repo-{i}",
                    "name": f"repo-{i}",
                    "private": i % 2 == 0,
                    "clone_url": f"https://github.example.invalid/jone/repo-{i}.git",
                    "html_url": "https://example.invalid/",
                    "pushed_at": "2026-01-01T00:00:00Z",
                    "description": f"Repo number {i}",
                    "language": "Python" if i % 2 == 0 else None,
                }
                for i in range(start, min(start + 100, total))
            ]
            return 200, items

        self.fake = support.FakeServer({
            ("GET", "/user"): user,
            ("GET", "/user/repos"): repos,
        })
        self.addCleanup(self.fake.stop)

    def test_connection_ok(self):
        client = GitHubClient(self.fake.base_url, token="good-token")
        self.assertEqual(client.test_connection(), "jone")

    def test_connection_401_redacts_token(self):
        client = GitHubClient(self.fake.base_url, token="bad-secret-token")
        with self.assertRaises(ApiError) as ctx:
            client.test_connection()
        self.assertEqual(ctx.exception.status, 401)
        self.assertNotIn("bad-secret-token", ctx.exception.message)

    def test_list_repos_paginates(self):
        client = GitHubClient(self.fake.base_url, token="good-token")
        repos = client.list_repos()
        self.assertEqual(len(repos), 102)
        self.assertEqual(repos[0]["full_name"], "jone/repo-0")
        self.assertFalse(repos[1]["private"])
        self.assertEqual(repos[0]["description"], "Repo number 0")
        self.assertEqual(repos[0]["language"], "Python")
        self.assertEqual(repos[1]["language"], "")
        pages = [r for r in self.fake.requests if r["path"] == "/user/repos"]
        self.assertEqual(len(pages), 2)


class TestGiteaClient(unittest.TestCase):
    def setUp(self):
        self.state = {"exists": False, "created": []}

        def user(record):
            return 200, {"login": "jone"}

        def get_repo(record):
            if self.state["exists"]:
                return 200, {"name": "demo"}
            return 404, {"message": "repo does not exist"}

        def create_repo(record):
            self.state["created"].append({"body": record["body"], "path": record["path"]})
            self.state["exists"] = True
            return 201, {"name": record["body"]["name"]}

        def delete_repo(record):
            self.state["created"].append({"body": None, "path": record["path"]})
            self.state["exists"] = False
            return 204, {}

        self.fake = support.FakeServer({
            ("GET", "/api/v1/user"): user,
            ("GET", "/api/v1/repos/jone/demo"): get_repo,
            ("POST", "/api/v1/user/repos"): create_repo,
            ("GET", "/api/v1/orgs/myorg"): lambda record: (200, {"login": "myorg"}),
            ("POST", "/api/v1/orgs/myorg/repos"): create_repo,
            ("DELETE", "/api/v1/repos/*"): delete_repo,
        })
        self.addCleanup(self.fake.stop)
        self.client = GiteaClient(self.fake.base_url, token="good-token", owner="jone")

    def test_connection_and_exists_flow(self):
        self.assertEqual(self.client.test_connection(), "jone")
        self.assertFalse(self.client.repo_exists("jone", "demo"))
        self.client.create_repo("demo", private=True, description="mirror", owner="jone")
        self.assertTrue(self.client.repo_exists("jone", "demo"))
        self.assertEqual(
            self.state["created"],
            [{"body": {"name": "demo", "private": True, "description": "mirror"},
              "path": "/api/v1/user/repos"}],
        )

    def test_create_repo_org_path(self):
        self.client.test_connection()
        self.client.create_repo("x", owner="myorg")
        self.assertEqual(self.state["created"][-1]["path"], "/api/v1/orgs/myorg/repos")

    def test_delete_repo(self):
        self.client.delete_repo("jone", "demo")
        self.assertEqual(self.state["created"][-1]["path"], "/api/v1/repos/jone/demo")
        self.assertFalse(self.state["exists"])

    def test_push_url(self):
        self.assertEqual(
            self.client.push_url("jone", "demo"),
            f"{self.fake.base_url}/jone/demo.git",
        )

    def test_auth_header_sent(self):
        self.client.test_connection()
        auth = self.fake.requests[-1]["headers"].get("Authorization")
        self.assertEqual(auth, "token good-token")


if __name__ == "__main__":
    unittest.main()
