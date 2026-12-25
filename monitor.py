"""LinkedIn job alerts on Telegram.

You should not need to edit this file. Your settings live in config.yml.

    python monitor.py            search, send new jobs to Telegram, remember them
    python monitor.py preview    search and print the jobs; send and save nothing
    python monitor.py test       send one test message to Telegram
"""
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import requests
import yaml
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.yml"
STATE_PATH = ROOT / "state" / "seen.json"
MAX_REMEMBERED_JOBS = 5000
PAGE_ATTEMPTS = 3


class SetupError(Exception):
    """Something the user needs to fix. Shown without a traceback."""


# ----------------------------
# Settings (config.yml)
# ----------------------------
def load_config(path=CONFIG_PATH) -> dict:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SetupError("config.yml is missing.")
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" near line {mark.line + 1}" if mark else ""
        raise SetupError(f"config.yml has a typo{where}. Check the quotes, commas and spacing.")
    return check_config(raw)


def check_config(raw) -> dict:
    if not isinstance(raw, dict):
        raise SetupError("config.yml is empty or not in the expected format.")

    searches = raw.get("searches")
    if not isinstance(searches, list) or not searches:
        raise SetupError("config.yml: 'searches' needs at least one search.")
    for i, search in enumerate(searches, 1):
        for field in ("keywords", "location"):
            value = search.get(field) if isinstance(search, dict) else None
            if not isinstance(value, str) or not value.strip():
                raise SetupError(f"config.yml: search number {i} needs '{field}' in quotes.")

    config = {"searches": searches}
    for field, default in (("posted_within_hours", 24), ("max_alerts_per_run", 25)):
        value = raw.get(field, default)
        if type(value) is not int or value < 1:
            raise SetupError(f"config.yml: '{field}' must be a whole number, 1 or more, without quotes.")
        config[field] = value

    for field in ("title_must_include", "title_must_not_include", "skip_companies"):
        value = raw.get(field) or []
        if not isinstance(value, list):
            raise SetupError(f'config.yml: \'{field}\' must be a list, like ["one", "two"].')
        config[field] = [str(x).strip().lower() for x in value if str(x).strip()]
    return config


def build_search_url(search: dict, hours: int) -> str:
    params = {
        "keywords": search["keywords"].strip(),
        "location": search["location"].strip(),
        "f_TPR": f"r{hours * 3600}",
    }
    return "https://www.linkedin.com/jobs/search?" + urlencode(params)


def has_phrase(text: str, phrase: str) -> bool:
    """Whole words only, so "intern" does not match "international"."""
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text.lower()) is not None


def is_wanted(job: dict, config: dict) -> bool:
    title = job["title"] or ""
    if (job["company"] or "").lower() in config["skip_companies"]:
        return False
    if any(has_phrase(title, p) for p in config["title_must_not_include"]):
        return False
    include = config["title_must_include"]
    return not include or any(has_phrase(title, p) for p in include)


# ----------------------------
# Memory (state/seen.json, committed back by GitHub Actions)
# ----------------------------
def load_seen_jobs(path=STATE_PATH) -> dict:
    """Jobs already handled, oldest first. A dict keeps order and has no repeats."""
    if not path.exists():
        return {}
    try:
        return dict.fromkeys(str(x) for x in json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, TypeError):
        raise SetupError("state/seen.json is damaged. Replace its contents with [] to start fresh.")


def save_seen_jobs(seen: dict, path=STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(seen)[-MAX_REMEMBERED_JOBS:], indent=2) + "\n", encoding="utf-8")


def stable_job_key(job_id, link):
    """Prefer LinkedIn's job id. If missing, fall back to a hash of the link."""
    if job_id:
        return f"job:{job_id}"
    if link:
        return f"linkhash:{hashlib.sha256(link.encode('utf-8')).hexdigest()[:24]}"
    return None


# ----------------------------
# Scraping
# ----------------------------
def make_driver():
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    if os.getenv("CHROME_BIN"):
        options.binary_location = os.environ["CHROME_BIN"]
    chromedriver = os.getenv("CHROMEDRIVER_BIN")
    service = Service(executable_path=chromedriver) if chromedriver else Service()
    return webdriver.Chrome(service=service, options=options)


def text_of(card, selector):
    el = card.select_one(selector)
    return (el.get_text(strip=True) or None) if el else None


def parse_jobs(html: str) -> list:
    jobs = []
    for card in BeautifulSoup(html, "html.parser").select("div.job-search-card"):
        match = re.search(r"jobPosting:(\d+)", card.get("data-entity-urn") or "")
        link_el = card.select_one("a.base-card__full-link")
        link = link_el.get("href") if link_el else None
        key = stable_job_key(match.group(1) if match else None, link)
        if not key:
            continue
        jobs.append({
            "key": key,
            "title": text_of(card, "h3.base-search-card__title"),
            "company": text_of(card, "h4.base-search-card__subtitle"),
            "location": text_of(card, "span.job-search-card__location"),
            "posted": text_of(card, "time.job-search-card__listdate--new, time.job-search-card__listdate"),
            "link": link,
        })
    return jobs


def load_page(url: str) -> tuple:
    """Return (page title, html) from a fresh browser."""
    driver = make_driver()
    try:
        driver.set_page_load_timeout(45)
        driver.get(url)
        WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
        time.sleep(3)
        return driver.title, driver.page_source
    finally:
        driver.quit()


def scrape_jobs(url: str) -> list:
    """LinkedIn sometimes answers with a sign-in page instead of jobs, so try again."""
    for attempt in range(1, PAGE_ATTEMPTS + 1):
        try:
            title, html = load_page(url)
            jobs = parse_jobs(html)
            if jobs:
                return jobs
            print(f"  No jobs on the page (attempt {attempt} of {PAGE_ATTEMPTS}). Page title: {title!r}")
        except Exception as e:
            print(f"  Page did not load (attempt {attempt} of {PAGE_ATTEMPTS}): {type(e).__name__}")
        if attempt < PAGE_ATTEMPTS:
            time.sleep(random.randint(5, 15))
    return []


# ----------------------------
# Telegram
# ----------------------------
def telegram_settings() -> tuple:
    token = (os.getenv("TELEGRAM_TOKEN") or "").strip()
    chat_id = (os.getenv("CHAT_ID") or "").strip()
    missing = [n for n, v in (("TELEGRAM_TOKEN", token), ("CHAT_ID", chat_id)) if not v]
    if missing:
        raise SetupError(f"Missing secret: {' and '.join(missing)}. See step 4 of the README.")
    return token, chat_id


def send_text(text: str, token: str, chat_id: str) -> bool:
    """Send one message. Errors never print the request URL, because it contains the token."""
    for _ in range(3):
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text},
                timeout=15,
            )
            result = response.json()
        except (requests.exceptions.RequestException, ValueError) as e:
            print(f"  Could not reach Telegram: {type(e).__name__}")
            return False
        if result.get("ok"):
            return True
        if response.status_code == 429:  # too many messages: wait as long as Telegram asks
            time.sleep(min(result.get("parameters", {}).get("retry_after", 5), 60) + 1)
            continue
        hint = {
            401: "TELEGRAM_TOKEN is wrong.",
            404: "TELEGRAM_TOKEN is wrong.",
            400: "CHAT_ID is probably wrong, or you have not pressed Start in your bot's chat.",
            403: "Open your bot in Telegram and press Start. Also check that CHAT_ID is your own id, not the bot's.",
        }.get(response.status_code, "")
        print(f"  Telegram refused the message: {result.get('description', 'unknown error')}. {hint}")
        return False
    print("  Telegram is still limiting messages; the rest will be sent on the next run.")
    return False


def format_message(job: dict) -> str:
    return (
        f"New job posted:\n"
        f"{job['title'] or '(unknown title)'} @ {job['company'] or '(unknown company)'}\n"
        f"{job['location'] or '(unknown location)'}\n"
        f"{job['link'] or '(no link)'}\n"
        f"Posted: {job['posted'] or '(unknown time)'}"
    )


# ----------------------------
# Modes
# ----------------------------
def send_test() -> None:
    token, chat_id = telegram_settings()
    if not send_text("Your LinkedIn job alerts are connected.", token, chat_id):
        raise SetupError("The test message was not sent. The reason is on the line above.")
    print("Test message sent. Check Telegram.")


def run(preview: bool = False) -> None:
    config = load_config()
    token, chat_id = (None, None) if preview else telegram_settings()
    if not preview:
        time.sleep(random.randint(5, 45))  # don't hit the site on exact clock times

    seen = load_seen_jobs()
    found = sent = 0
    send_failed = False
    try:
        for i, search in enumerate(config["searches"]):
            if i:
                time.sleep(random.randint(3, 10))
            print(f"Searching: {search['keywords']} in {search['location']}")
            jobs = scrape_jobs(build_search_url(search, config["posted_within_hours"]))
            found += len(jobs)
            print(f"  {len(jobs)} jobs on the page")

            for job in jobs:
                if job["key"] in seen:
                    continue
                if not is_wanted(job, config):
                    seen[job["key"]] = None
                    continue
                if sent >= config["max_alerts_per_run"]:
                    break
                if preview:
                    print(f"  WOULD SEND: {job['title']} @ {job['company']} ({job['location']})")
                elif not send_text(format_message(job), token, chat_id):
                    send_failed = True
                    break
                else:
                    time.sleep(1)  # Telegram allows about one message a second
                seen[job["key"]] = None  # only once sent, so a failed one is tried again
                sent += 1
            if send_failed:
                break
    finally:
        if not preview:
            save_seen_jobs(seen)

    print(f"Done. {sent} {'would be ' if preview else ''}sent.")
    if send_failed:
        raise SetupError("A Telegram message failed. The reason is above; unsent jobs are tried again next run.")
    if not found:
        print("WARNING: no jobs found. Either nothing matches your searches, or LinkedIn "
              "showed its sign-in page. If it keeps happening, try broader keywords.")


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    modes = {"run": run, "preview": lambda: run(preview=True), "test": send_test}
    if mode not in modes:
        print(f"Unknown mode {mode!r}. Use one of: {', '.join(modes)}")
        return 2
    try:
        modes[mode]()
        return 0
    except SetupError as e:
        print(f"::error::{e}" if os.getenv("GITHUB_ACTIONS") else f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
