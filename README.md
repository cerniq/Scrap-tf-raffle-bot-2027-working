# scrap-tf — Scrap.TF Raffle Bot

Automated bot that joins public raffles on [scrap.tf/raffles](https://scrap.tf/raffles). It scrolls the full raffle list, queues every unentered raffle (oldest first), joins them one by one with human-like delays, and refreshes the list every 30 minutes to automatically pick up new raffles.

## Requirements

- **Python 3.14** (the project is developed and tested on 3.14)
- **pip**
- **Chromium** browser (installed for Playwright below)

### Python packages

| Package      | Purpose                                        |
| ------------ | ---------------------------------------------- |
| `requests`   | Downloads the NopeCHA automation extension      |
| `playwright` | Browser automation (Chromium, async API)        |

Everything else used by the script (`asyncio`, `json`, `os`, `random`, `zipfile`, `pathlib`) is part of the Python standard library.

## Installation

1. Clone / open the project.

2. Install the Python dependencies:

   ```powershell
   pip install requests playwright
   ```

3. Install the Playwright Chromium browser:

   ```powershell
   playwright install chromium
   ```

   If `python`/`playwright` are not on PATH, use the full interpreter path instead, e.g.:

   ```powershell
   C:\Python314\python.exe -m pip install requests playwright
   C:\Python314\python.exe -m playwright install chromium
   ```

4. The bot downloads and configures the **NopeCHA** extension automatically on first run. The API key is set inside `scrap_tf.py` (`NOPECHA_API_KEY`).

## First-run login

The browser opens in a visible window. On the first run you must sign in to Scrap.TF through Steam:

1. The bot opens `https://scrap.tf/raffles`.
2. If you are not logged in, it pauses and asks you to press **ENTER** in the terminal.
3. Sign in via Steam in the opened browser, return to the raffles page, then press ENTER.

Your login is saved in the persistent profile (`scrap_browser_profile/`), so you won't need to log in again.

## Usage

### From Visual Studio (recommended)

Open `scrap-tf.slnx` and run `scrap_tf.py` using the Python 3.14 interpreter.

### From the command line

```powershell
cd C:\Users\User\source\repos\scrap-tf\scrap-tf
C:\Python314\python.exe scrap_tf.py
```

Stop the bot with **Ctrl+C**. It prints a summary of how many raffles it joined.

## Configuration

All settings live at the top of `scrap_tf.py`:

| Setting                    | Default                     | Description                                             |
| -------------------------- | --------------------------- | ------------------------------------------------------- |
| `NOPECHA_API_KEY`          | `sk_...`                    | NopeCHA API key for solving Turnstile / CAPTCHA         |
| `RAFFLES_URL`              | `https://scrap.tf/raffles`  | Raffle list URL                                         |
| `MIN_DELAY` / `MAX_DELAY`  | `20` / `180`                | Random delay (seconds) between successful joins         |
| `MAX_SCROLL_ATTEMPTS`      | `60`                        | Max scrolls used to load the full raffle list           |
| `REFRESH_INTERVAL_SECONDS` | `1800`                      | How often the list is reloaded for new raffles (30 min) |
| `USER_DATA_DIR`            | `./scrap_browser_profile`   | Persistent browser profile (keeps your login)           |
| `EXTENSION_DIR`            | `./nopecha_extension`       | Where the NopeCHA extension is installed                |

## How it works

1. Loads the raffle list and scrolls to the bottom.
2. Collects every unentered raffle (oldest first) into a queue.
3. Visits each raffle, waits for NopeCHA to solve any CAPTCHA, and clicks **Enter Raffle**.
4. After each join, waits a random delay to appear human.
5. A background task reloads the raffle list every 30 minutes and appends any new raffles to the queue, so the bot keeps running continuously.

## Troubleshooting

- **`Target page, context or browser has been closed`** — a refresh tab was closed or crashed. The refresh loop opens a fresh tab each cycle, so this is non-fatal and recovers on the next interval.
- **NopeCHA errors** — make sure the API key in `scrap_tf.py` is valid and has credits.
- **Chromium missing** — run `playwright install chromium`.

---

Made with ❤ by **Green Bean** and **DeepSeek**.
