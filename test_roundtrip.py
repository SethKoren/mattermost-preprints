"""Exercise the entire send path against an in-memory stand-in for both servers."""
import base64
import contextlib
import io
import json
import os
import unittest
from unittest.mock import patch

import delivery
from test_preprints import KEY, URL


class Response(io.BytesIO):
    status = 200


class RoundTrip(unittest.TestCase):
    @patch.dict(os.environ, GITHUB_REPOSITORY="example/group", DEFAULT_BRANCH="main", GH_TOKEN="fake")
    def test_two_runs_one_message(self):
        history, messages = {}, []
        revision = 0

        def serve(req, timeout):
            nonlocal history, revision
            if req.full_url == URL:
                self.assertIsNone(req.get_header("Authorization"))
                self.assertEqual(req.method, "POST")
                self.assertEqual(history["example/group"][KEY], "pending")
                messages.append(json.loads(req.data))
                return Response(b"ok")
            self.assertTrue(req.full_url.startswith("https://api.github.com/repos/example/group/contents/deliveries.json"))
            self.assertEqual(req.get_header("Authorization"), "Bearer fake")
            if req.method == "GET":
                encoded = base64.b64encode(json.dumps(history).encode()).decode()
                result = dict(content=encoded, sha=str(revision))
            else:
                self.assertEqual(req.method, "PUT")
                data = json.loads(req.data)
                self.assertEqual(data["sha"], str(revision))
                self.assertEqual(data["branch"], "main")
                history = json.loads(base64.b64decode(data["content"]))
                revision += 1
                result = dict(content=dict(sha=str(revision)))
            return Response(json.dumps(result).encode())

        with patch("urllib.request.OpenerDirector.open", side_effect=serve), contextlib.redirect_stdout(io.StringIO()):
            for _ in range(2):
                delivery.run({KEY: "Zoë"}, delivery.Ledger(), True, URL)
        self.assertEqual(messages, [{"text": "Zoë"}])
        self.assertEqual(history["example/group"][KEY], "posted")
        self.assertEqual(revision, 2)

    def test_error_hides_secret(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=OSError(URL)):
            with self.assertRaises(RuntimeError) as err:
                delivery.send(URL, "message")
        self.assertNotIn(URL, str(err.exception))

    def test_redirect_refused(self):
        self.assertIsNone(delivery.NoRedirect().redirect_request(None, None, 307, "", {}, URL))
