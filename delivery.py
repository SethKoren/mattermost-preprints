"""Preview or send the prepared papers. Only this step needs credentials."""
import base64
import json
import os
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request

from papers import ID, config


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, method, data=None, headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {},
                                 data=None if data is None else json.dumps(data).encode())
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=35) as response:
            return response.status, response.read()
    except Exception as exc:
        # URLs, redirects and server error bodies can contain the webhook secret.
        raise RuntimeError(f"Request failed ({type(exc).__name__}, status {getattr(exc, 'code', '?')})") from None


def send(url, text):
    status, body = request(url, "POST", {"text": text})
    if status != 200 or body.strip() != b"ok":
        raise RuntimeError("Mattermost did not confirm delivery")


class Ledger:
    def __init__(self):
        self.repo = os.environ["GITHUB_REPOSITORY"]
        self.branch = os.environ["DEFAULT_BRANCH"]
        self.url = f"https://api.github.com/repos/{self.repo}/contents/deliveries.json"
        self.headers = {"Authorization": "Bearer " + os.environ["GH_TOKEN"]}
        _, raw = request(self.url + "?" + urllib.parse.urlencode({"ref": self.branch}),
                         "GET", headers=self.headers)
        file = json.loads(raw)
        self.sha = file["sha"]
        self.data = json.loads(base64.b64decode(file["content"]))
        self.entries = self.data.setdefault(self.repo, {})
        if not isinstance(self.entries, dict) or any(
                not ID.fullmatch(k) or v not in ("pending", "posted", "skip")
                for k, v in self.entries.items()):
            raise ValueError("Invalid deliveries.json")

    def save(self, key, status):
        self.entries[key] = status
        raw = (json.dumps(self.data, indent=2, sort_keys=True) + "\n").encode()
        _, response = request(self.url, "PUT", {
            "message": f"Record {key} as {status}", "branch": self.branch,
            "content": base64.b64encode(raw).decode(), "sha": self.sha
        }, self.headers)
        self.sha = json.loads(response)["content"]["sha"]


def run(matches, ledger, live=False, url="", limit=5):
    pending = [k for k, v in ledger.entries.items() if v == "pending"]
    fresh = {k: v for k, v in matches.items() if k not in ledger.entries}
    print(len(fresh), "unannounced match(es)")
    for key, text in fresh.items():
        if not ID.fullmatch(key) or not isinstance(text, str) or not text.strip():
            raise ValueError("Invalid candidate")
        if not live:
            print("\nPreview", key)
            for line in text.splitlines():
                print("| " + line)
    if pending:
        raise RuntimeError("Check Mattermost before resolving pending IDs in deliveries.json: "
                           + ", ".join(pending))
    if not live:
        if len(fresh) > limit:
            print("Above max_posts. Sending this batch would be blocked.")
        return
    if len(fresh) > limit:
        raise RuntimeError("Over max_posts. Nothing sent. Narrow the dates or review the limit.")
    if not re.fullmatch(r"https://[\w.-]+(?::\d+)?(?:/[\w.-]+)*/hooks/[\w-]+", url, re.ASCII):
        raise ValueError("Set MATTERMOST_WEBHOOK to an HTTPS incoming webhook")
    for key, text in fresh.items():
        ledger.save(key, "pending")
        send(url, text)
        ledger.save(key, "posted")
        print("Confirmed", key)


if __name__ == "__main__":
    if sys.argv[1] not in ("preview", "send"):
        raise ValueError("Expected preview or send")
    run(json.loads(Path(sys.argv[2]).read_text()), Ledger(), sys.argv[1] == "send",
        os.getenv("MATTERMOST_WEBHOOK", ""), config()["max_posts"])
