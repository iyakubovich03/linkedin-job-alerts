# LinkedIn Job Alerts

Get a Telegram message when a new job matching your search shows up on LinkedIn.

It runs for free on GitHub, so your computer can be off. You don't need to write code or give it a LinkedIn login. Setup takes about 10 minutes.

```
New job posted:
Software Engineer, New Grad @ Acme
New York, NY
https://www.linkedin.com/jobs/view/...
Posted: 2 hours ago
```

## What you will change

| What | Where | Required? |
|---|---|---|
| `TELEGRAM_TOKEN` | GitHub secret (step 4) | Yes |
| `CHAT_ID` | GitHub secret (step 4) | Yes |
| `keywords` and `location` | `config.yml` (step 5) | Yes |
| Job age, title words, companies to skip, message limit | `config.yml` (step 5) | Optional |
| How often it runs | `.github/workflows/monitor.yml` | Optional |

You need a [GitHub](https://github.com/signup) account and the [Telegram](https://telegram.org) app.

## Setup

### 1. Make your own copy

At the top of this page, click **Use this template** → **Create a new repository**. Give it any name, choose **Public**, and click **Create repository**.

Don't use Fork: GitHub turns scheduled runs off in forks.

> **Public or private?** GitHub Actions is free without a limit on public repositories. Your token and chat ID stay hidden either way, but anyone can see your searches in a public one. If you choose Private, the free plan has a monthly limit of 2,000 minutes, so [run it less often](#change-how-often-it-runs), such as every 3 hours.

### 2. Create a Telegram bot

1. In Telegram, search for **@BotFather** (the one with the blue check) and press **Start**.
2. Send `/newbot`.
3. Choose a name, then a username that ends in `bot`.
4. BotFather replies with a token like `1234567890:AAExampleExampleExample`. Copy it. This is your **`TELEGRAM_TOKEN`**.

Treat the token like a password. Never put it in `config.yml` or any other file.

### 3. Get your chat ID

1. Open the link to your new bot in BotFather's message, press **Start**, and send it any message, such as `hi`. The bot can't message you until you do this.
2. In your browser, open this address with your own token in place of `YOUR_TOKEN` (keep the word `bot` right before it):

   ```
   https://api.telegram.org/botYOUR_TOKEN/getUpdates
   ```
3. Find `"chat":{"id":123456789`. That number is your **`CHAT_ID`**.

If you only see `"result":[]`, send your bot another message and refresh the page.

### 4. Add both to GitHub

In **your copy** of the repository, go to **Settings** → **Secrets and variables** → **Actions** → **New repository secret**. Add these two, with the names typed exactly like this:

| Name | Secret |
|---|---|
| `TELEGRAM_TOKEN` | the token from step 2 |
| `CHAT_ID` | the number from step 3 |

### 5. Choose your jobs

Open [`config.yml`](config.yml) in your copy, click the pencil icon, make your changes, and click **Commit changes**.

| Field | What it does | Example |
|---|---|---|
| `keywords` | What you'd type in LinkedIn's search box | `"Data Analyst Intern"` |
| `location` | City, state or country | `"New York, NY"` |
| `posted_within_hours` | Only jobs posted in the last X hours | `24` |
| `title_must_include` | Only send jobs whose title has at least one of these. `[]` for no filter | `["intern", "new grad"]` |
| `title_must_not_include` | Never send jobs whose title has any of these | `["senior", "staff"]` |
| `skip_companies` | Never send jobs from these companies | `["Lensa"]` |
| `max_alerts_per_run` | Most messages in one run; the rest come next run | `25` |

For more than one search, add another block:

```yaml
searches:
  - keywords: "Software Engineer New Grad"
    location: "United States"

  - keywords: "Data Analyst Intern"
    location: "New York, NY"
```

### 6. Test it

Open the **Actions** tab. If GitHub asks, enable workflows. Click **Job Alerts** on the left, then **Run workflow**, and pick a mode:

1. **test** sends one message to your Telegram. Do this first.
2. **preview** shows which jobs it would send, without sending them. Click the finished run, then **job-alerts**, then the **Job alerts** step to read the list.
3. **run** sends real alerts.

That's it. From now on it checks by itself about once an hour. The first run can send up to 25 messages, because every job is new to it.

## Change how often it runs

In `.github/workflows/monitor.yml`, edit the `cron` line:

| Every | Line |
|---|---|
| hour (default) | `- cron: "17 * * * *"` |
| 3 hours | `- cron: "17 */3 * * *"` |
| day at 13:17 UTC | `- cron: "17 13 * * *"` |

GitHub treats the schedule as a request. Runs are often late, and some are skipped, so don't expect one exactly every hour. Keep `posted_within_hours` at 24 so that a skipped run doesn't make you miss jobs.

To pause the alerts, open **Actions** → **Job Alerts** → **•••** → **Disable workflow**.

## Something not working?

Open the **Actions** tab and click the latest run. Errors appear in plain words.

| Problem | Fix |
|---|---|
| `Missing secret` | Repeat step 4. The names must match exactly, and they must be in your copy. |
| `Unauthorized` or `Not Found` | The token is wrong. Copy it from BotFather again. |
| `chat not found` or `Forbidden` | Press **Start** in your bot's chat, then check `CHAT_ID`. |
| `config.yml has a typo` | Check that line for a missing quote, comma or space. |
| `No jobs on the page` | LinkedIn sometimes shows a sign-in page. It tries 3 times, then again on the next run. If it happens every time, try broader keywords. |
| It ran, but sent nothing | There may be nothing new, or your title filters are too strict. Use **preview** to check. |
| `Permission denied` when saving | **Settings** → **Actions** → **General** → **Workflow permissions** → **Read and write permissions**. |
| Get old jobs sent again | Replace everything in `state/seen.json` with `[]`. |

## Limits

- It reads the first page of results for each search, about 60 jobs. Several narrow searches find more than one broad one.
- It uses LinkedIn's public job page, which ignores the experience level and remote filters. Use the title fields instead.
- It depends on how that page is built, so a LinkedIn redesign can break it.

## Run it on your computer (optional)

You need Python 3.10 or newer and Google Chrome.

```bash
pip install -r requirements.txt
python monitor.py preview
```

To send messages, set `TELEGRAM_TOKEN` and `CHAT_ID` as environment variables, then use `python monitor.py test` or `python monitor.py`. Run the tests with `python -m unittest discover tests`.

## Please note

This project is not connected to LinkedIn. LinkedIn's [User Agreement](https://www.linkedin.com/legal/user-agreement) does not allow automated scraping, so using this is your own decision and your own risk. It never signs in to a LinkedIn account. Keep it to personal use and a low frequency.

## License

[MIT](LICENSE)
