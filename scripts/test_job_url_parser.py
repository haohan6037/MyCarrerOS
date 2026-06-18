from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("mycareeros_server", ROOT / "backend" / "server.py")
SERVER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(SERVER)


class JobUrlParserTests(unittest.TestCase):
    def test_seek_split_view_fetches_the_selected_job_detail(self) -> None:
        split_view = "https://nz.seek.com/Vista-Group-International-jobs/at-this-company?jobId=92738527&type=standard"

        resolved = SERVER.resolve_job_fetch_url(split_view)

        self.assertEqual(resolved, "https://nz.seek.com/job/92738527?type=standard")
        self.assertEqual(
            SERVER.resolve_job_fetch_url("https://nz.seek.com/job/92738527?type=standard"),
            "https://nz.seek.com/job/92738527?type=standard",
        )

    def test_feature_model_override_inherits_shared_connection(self) -> None:
        settings = {
            "ai_provider": "oMLX",
            "ai_api_base": "http://127.0.0.1:8000/v1",
            "ai_api_key": "local",
            "ai_model": "Qwen-default",
            "ai_job_match_model": "Qwen-match",
            "ai_jd_translation_model": "",
        }

        matching = SERVER.resolve_ai_settings(settings, "job_match")
        translation = SERVER.resolve_ai_settings(settings, "jd_translation")

        self.assertEqual(matching["ai_model"], "Qwen-match")
        self.assertEqual(matching["ai_api_base"], settings["ai_api_base"])
        self.assertEqual(translation["ai_model"], "Qwen-default")
        self.assertEqual(translation["ai_model_source"], "ai_model")

    def test_extracts_seek_job_from_apollo_server_state(self) -> None:
        long_responsibilities = "".join(
            f"<p>Responsibility {index}: design and improve reliable network data services.</p>"
            for index in range(40)
        )
        job = {
            "__typename": "Job",
            "title": "Senior Software Engineer",
            "abstract": "Design and build secure network data platforms.",
            'content2({"zone":"anz-2"})': (
                "<strong>About the role</strong><br>Design and build network data platforms."
                "<ul><li>NodeJS and Angular experience</li><li>Docker or Kubernetes</li></ul>"
                f"{long_responsibilities}"
            ),
            "salary": {"label": "$150,000 - $160,000 per annum"},
            "advertiser": {'name({"locale":"en-NZ"})': "Absolute IT Limited"},
            "location": {'label({"locale":"en-NZ","type":"LONG"})': "Auckland CBD, Auckland"},
            "workTypes": {'label({"locale":"en-NZ"})': "Full time"},
        }
        state = {
            "ROOT_QUERY": {
                'jobDetails:{"id":"92763491"}': {
                    "__typename": "JobDetails",
                    "job": job,
                    'workArrangements({"channel":"JDV"})': {
                        "arrangements": [{"type": "ONSITE", "label": "On-site"}]
                    },
                }
            }
        }
        html = (
            "<html><head><title>Senior Software Engineer Job - SEEK</title></head>"
            "<body><main></main><script data-automation=\"server-state\">"
            f"window.SEEK_APOLLO_DATA = {json.dumps(state)};"
            "</script></body></html>"
        )

        result = SERVER.extract_job_page_content(html, "https://nz.seek.com/job/92763491")

        self.assertEqual(result["title"], "Senior Software Engineer")
        self.assertEqual(result["company"], "Absolute IT Limited")
        self.assertEqual(result["location"], "Auckland CBD, Auckland")
        self.assertEqual(result["workMode"], "On-site")
        self.assertEqual(result["salaryText"], "$150,000 - $160,000 per annum")
        self.assertIn("NodeJS and Angular experience", result["cleanedText"])
        self.assertGreater(len(result["cleanedText"]), 2_000)
        self.assertTrue(result["hasEmbeddedJobData"])


if __name__ == "__main__":
    unittest.main()
