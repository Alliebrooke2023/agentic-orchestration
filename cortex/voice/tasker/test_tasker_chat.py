import unittest
from tasker_chat import create_app


class ConversationTest(unittest.TestCase):
    def test_two_turns_and_stop(self):
        seen = []
        def complete(messages):
            seen.append(messages)
            return "42"
        token = "a" * 32
        client = create_app(token, complete).test_client()
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(client.post("/session").status_code, 403)
        session = client.post("/session", headers=headers).json["session"]
        def turn(text):
            return client.post("/turn", headers=headers, json={"session": session, "text": text})
        self.assertEqual(turn("Remember 42").status_code, 200)
        self.assertEqual(turn("Which number?").json["reply"], "42")
        self.assertEqual(seen[-1][0]["role"], "system")
        self.assertIn("wit", seen[-1][0]["content"])
        self.assertEqual([m["content"] for m in seen[-1][1:]], ["Remember 42", "42", "Which number?"])
        self.assertTrue(turn("Jarvis, stop listening.").json["stopped"])
        self.assertEqual(turn("Hello").status_code, 409)
