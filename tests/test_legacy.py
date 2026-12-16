"""Offline contract check without registering a webhook or contacting Mac."""

import os
import runpy
from unittest import TestCase
from unittest.mock import Mock, patch


class Legacy(TestCase):
    def test_pending_approval(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TELEGRAM_BOT_TOKEN": "0:placeholder",
                    "GROQ_API_KEY": "placeholder",
                    "MAC_SERVER_URL": "https://mac.invalid",
                },
                clear=True,
            ),
            patch("dotenv.load_dotenv"),
            patch("telebot.TeleBot.send_message"),
            patch("telebot.TeleBot.answer_callback_query"),
            patch("groq.Groq"),
            patch("requests.get") as get,
            patch("requests.post") as post,
        ):
            app = runpy.run_path("freelancehuntNinja.py")
            get.return_value.status_code = 200
            post.return_value.status_code = 200
            approve = Mock(data="send_42")
            app["handle_send"](approve)
            post.assert_not_called()
            app["pending_bids"][42] = {
                "project": {"link": "https://project.invalid"},
                "result": {"message": "draft", "days": 3, "price_max": 200},
            }
            app["handle_send"](approve)
            app["handle_send"](approve)
            post.assert_called_once_with(
                "https://mac.invalid/webhook/submit",
                json={
                    "project_id": 42,
                    "url": "https://project.invalid",
                    "message": "draft",
                    "days": 3,
                    "price": 200,
                },
                timeout=10,
            )
            response = (
                app["flask_app"]
                .test_client()
                .post("/callback", json={"status": "success"})
            )
            self.assertEqual(response.json, {"status": "ok"})
            self.assertNotIn(42, app["pending_bids"])
