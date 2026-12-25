import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

CARD = """<div class="job-search-card" data-entity-urn="urn:li:jobPosting:{id}">
<a class="base-card__full-link" href="https://x.test/{id}"></a>
<h3 class="base-search-card__title"> {title} </h3>
{company}<span class="job-search-card__location">NYC</span>
<time class="job-search-card__listdate">1 hour ago</time></div>"""


def card(id, title="Engineer", company="Acme"):
    tag = f'<h4 class="base-search-card__subtitle"><a>{company}</a></h4>' if company else ""
    return CARD.format(id=id, title=title, company=tag)


def config(**extra):
    return monitor.check_config({"searches": [{"keywords": "a & b", "location": "New York, NY"}], **extra})


class Settings(unittest.TestCase):
    def test_shipped_config_is_valid(self):
        monitor.load_config()

    def test_url(self):
        c = config()
        self.assertEqual(
            monitor.build_search_url(c["searches"][0], 24),
            "https://www.linkedin.com/jobs/search?keywords=a+%26+b&location=New+York%2C+NY&f_TPR=r86400")

    def test_mistakes_are_explained(self):
        for bad in (None, {}, {"searches": []}, {"searches": [{"keywords": "x"}]}, {"searches": ["x"]}):
            with self.assertRaises(monitor.SetupError):
                monitor.check_config(bad)
        for extra in ({"posted_within_hours": "24"}, {"max_alerts_per_run": 0}, {"skip_companies": "Lensa"}):
            with self.assertRaises(monitor.SetupError):
                config(**extra)

    def test_yaml_typo_names_the_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "config.yml"
            p.write_text('searches:\n  - keywords: "a\n')
            with self.assertRaisesRegex(monitor.SetupError, "typo near line"):
                monitor.load_config(p)

    def test_filters(self):
        c = config(title_must_include=["intern", "new grad"], title_must_not_include=["Sr"], skip_companies=["LENSA"])
        want = lambda t, co="Acme": monitor.is_wanted({"title": t, "company": co}, c)
        self.assertTrue(want("Software Intern"))
        self.assertTrue(want("Engineer (New Grad)"))
        self.assertFalse(want("International Sales"))
        self.assertFalse(want("Sr. Intern Wrangler"))
        self.assertFalse(want("Software Intern", "Lensa"))
        self.assertTrue(want("Software Intern", None))


class Running(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "seen.json"
        real_load, real_save = monitor.load_seen_jobs, monitor.save_seen_jobs
        self.sent = []
        self.fail = False
        html = card(1) + card(2, company=None) + card(3, "Senior Engineer") + card(4)

        def send(text, token, chat_id):
            if self.fail:
                return False
            self.sent.append(text)
            return True

        self.config = config(title_must_not_include=["senior"], max_alerts_per_run=2)
        for name, value in {
            "load_config": lambda: self.config,
            "load_seen_jobs": lambda: real_load(self.state),
            "save_seen_jobs": lambda s: real_save(s, self.state),
            "load_page": lambda url: ("title", html),
            "send_text": send,
        }.items():
            p = mock.patch.object(monitor, name, value)
            p.start()
            self.addCleanup(p.stop)
        for p in (mock.patch.object(monitor.time, "sleep"), mock.patch("builtins.print"),
                  mock.patch.dict("os.environ", {"TELEGRAM_TOKEN": "t", "CHAT_ID": "1"})):
            p.start()
            self.addCleanup(p.stop)

    def test_limit_carries_over_and_nothing_repeats(self):
        monitor.run()
        self.assertEqual(len(self.sent), 2)
        monitor.run()
        monitor.run()
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(len(set(self.sent)), 3)

    def test_failed_message_is_tried_again(self):
        self.fail = True
        with self.assertRaises(monitor.SetupError):
            monitor.run()
        self.fail = False
        monitor.run()
        self.assertEqual(len(self.sent), 2)

    def test_preview_sends_and_saves_nothing(self):
        monitor.run(preview=True)
        self.assertEqual(self.sent, [])
        self.assertFalse(self.state.exists())

    def test_missing_secret_is_explained(self):
        with mock.patch.dict("os.environ", {"CHAT_ID": ""}):
            with self.assertRaisesRegex(monitor.SetupError, "CHAT_ID"):
                monitor.run()

    def test_sign_in_page_is_retried(self):
        pages = iter([("Sign Up", "<html></html>"), ("Jobs", card(9))])
        with mock.patch.object(monitor, "load_page", lambda url: next(pages)):
            self.assertEqual(len(monitor.scrape_jobs("u")), 1)


if __name__ == "__main__":
    unittest.main()
