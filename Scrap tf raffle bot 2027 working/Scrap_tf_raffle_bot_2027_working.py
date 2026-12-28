import asyncio
import json
import os
import random
import zipfile
from pathlib import Path
import requests
from playwright.async_api import async_playwright, Error as PlaywrightError

# ================= CONFIGURATION =================
NOPECHA_API_KEY = "sk_LnRgkhxTi9idGD4-p9v7pYRUSP3Ng-Mgb3SwFiI8xt4"
RAFFLES_URL = "https://scrap.tf/raffles"

# Delay range (in seconds) after successfully joining a raffle
MIN_DELAY = 40
MAX_DELAY = 240

# Max scroll iterations to ensure we reach the very bottom (oldest raffles)
MAX_SCROLL_ATTEMPTS = 60

# How often (in seconds) to reload the raffle list page and enqueue new raffles
REFRESH_INTERVAL_SECONDS = 30 * 60

EXTENSION_DIR = Path("./nopecha_extension").resolve()
USER_DATA_DIR = Path("./scrap_browser_profile").resolve()
# =================================================

# Shared locators
ENTER_BTN_SELECTOR = (
    "button[onclick*='EnterRaffle']:visible, "
    "button#raffle-enter:visible, "
    "button:has-text('Enter Raffle'):visible"
)
LEAVE_BTN_SELECTOR = "button:has-text('Leave Raffle'):visible"
CAPTCHA_IFRAME_SELECTOR = (
    "iframe[src*='captcha']:visible, "
    "iframe[src*='turnstile']:visible, "
    "iframe[src*='challenges.cloudflare.com']:visible"
)


def setup_nopecha_extension(api_key: str, ext_dir: Path) -> Path:
    """Downloads the NopeCHA automation extension and injects the API key into manifest.json."""
    manifest_path = ext_dir / "manifest.json"

    if not manifest_path.exists():
        print("[*] Downloading NopeCHA Chromium automation extension...")
        ext_dir.mkdir(parents=True, exist_ok=True)
        zip_path = ext_dir / "chromium_automation.zip"

        url = "https://github.com/NopeCHALLC/nopecha-extension/releases/latest/download/chromium_automation.zip"
        response = requests.get(url, timeout=30)
        response.raise_for_status()

        with open(zip_path, "wb") as f:
            f.write(response.content)

        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            zip_ref.extractall(ext_dir)

        os.remove(zip_path)
        print("[+] NopeCHA extension extracted.")

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    if "nopecha" not in manifest:
        manifest["nopecha"] = {}
    manifest["nopecha"]["key"] = api_key

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print("[+] NopeCHA API key configured in manifest.json.")
    return ext_dir


async def safe_goto(page, url: str, timeout: int = 30000):
    """Navigates to a URL safely, handling redirects, Cloudflare reloads, and ERR_ABORTED."""
    for attempt in range(3):
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            return
        except PlaywrightError as e:
            err_msg = str(e)
            if any(
                msg in err_msg
                for msg in [
                    "interrupted by another navigation",
                    "net::ERR_ABORTED",
                    "frame was detached",
                ]
            ):
                print(
                    f"    [*] Navigation interrupted/reloaded (attempt {attempt + 1}/3), waiting for page to settle..."
                )
                await asyncio.sleep(2.5)
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
                if url.split("://", 1)[-1] in page.url:
                    return
            else:
                raise


async def load_all_raffles(page):
    """Scrolls down the main raffles page until all active raffles are loaded."""
    print("[*] Scrolling to load all active raffles...")
    last_count = 0
    stagnant_rounds = 0

    for _ in range(MAX_SCROLL_ATTEMPTS):
        current_count = await page.locator("div.panel-raffle").count()

        done_loading = await page.locator("text=That's all, folks!").is_visible()
        if done_loading:
            break

        if current_count == last_count:
            stagnant_rounds += 1
            if stagnant_rounds >= 4:
                break
        else:
            stagnant_rounds = 0
            last_count = current_count

        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)

    total = await page.locator("div.panel-raffle").count()
    print(f"[+] Loaded {total} total active raffles on page.")


async def scrape_unentered_raffles(page) -> list[str]:
    """Extracts URLs of all unjoined raffles and reverses them so oldest are joined first."""
    unentered_panels = page.locator("div.panel-raffle:not(.raffle-entered)")
    count = await unentered_panels.count()
    print(f"[*] Found {count} unjoined raffles.")

    raffle_urls = []
    for i in range(count):
        panel = unentered_panels.nth(i)
        link = panel.locator("a[href^='/raffles/']").first
        href = await link.get_attribute("href")
        if href:
            full_url = f"https://scrap.tf{href}" if href.startswith("/") else href
            if full_url not in raffle_urls:
                raffle_urls.append(full_url)

    # Reverse the order so the bottom-most (oldest) raffles are joined first
    raffle_urls.reverse()
    print("[+] Reversed raffle queue: joining oldest raffles first.")
    return raffle_urls


async def refresh_loop(context, queue, seen, stop_event):
    """Periodically reloads the raffle list page and enqueues any newly-appeared raffles.

    Opens a fresh tab on each refresh and closes it afterward, so a closed or
    crashed tab can never break the loop. Joined raffles are filtered out
    automatically because scrape_unentered_raffles only picks unentered panels.
    """
    print(f"[*] Started raffle refresh loop (every {REFRESH_INTERVAL_SECONDS}s).")
    while not stop_event.is_set():
        try:
            await asyncio.sleep(REFRESH_INTERVAL_SECONDS)
            print("[*] Reloading raffle page to check for new raffles...")

            scrape_page = await context.new_page()
            try:
                await safe_goto(scrape_page, RAFFLES_URL)
                await asyncio.sleep(3)
                await load_all_raffles(scrape_page)
                new_urls = await scrape_unentered_raffles(scrape_page)

                added = 0
                for url in new_urls:
                    if url not in seen:
                        seen.add(url)
                        await queue.put(url)
                        added += 1

                print(f"[+] Added {added} new raffle(s) to the queue.")
            finally:
                try:
                    await scrape_page.close()
                except Exception:
                    pass
        except Exception as e:
            print(f"[!] Error during raffle refresh: {e} (will retry next interval)")


async def scroll_inside_raffle(page):
    """Scrolls down inside an individual raffle page so the Enter button is in view."""
    for _ in range(6):
        await page.evaluate("window.scrollBy(0, 700)")
        await asyncio.sleep(0.35)

        btn = page.locator(f"{ENTER_BTN_SELECTOR}, {LEAVE_BTN_SELECTOR}").first

        if await btn.count() > 0:
            try:
                await btn.scroll_into_view_if_needed()
            except Exception:
                pass
            break


async def join_raffle(page, url: str, index: int, total: int = None) -> bool:
    """Navigates to a raffle page, scrolls down to the button, waits for CAPTCHA, and enters."""
    if total is not None:
        print(f"[{index}/{total}] Visiting {url} ...")
    else:
        print(f"[{index}] Visiting {url} ...")
    try:
        await safe_goto(page, url, timeout=30000)
        await asyncio.sleep(1.5)

        # Scroll down past long raffle descriptions to reveal the buttons
        await scroll_inside_raffle(page)

        leave_btn = page.locator(LEAVE_BTN_SELECTOR)
        if await leave_btn.count() > 0:
            print(f"    [-] Already joined {url}, skipping.")
            return False

        enter_btn = page.locator(ENTER_BTN_SELECTOR).first

        if await enter_btn.count() == 0:
            print("    [*] Button not immediately visible, scrolling to bottom & waiting...")
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            try:
                await enter_btn.wait_for(state="visible", timeout=12000)
            except Exception:
                print(f"    [!] Enter button not found on {url} (raffle may have ended or requires a password).")
                return False

        # Ensure the Enter Raffle button is centered in the viewport
        await enter_btn.scroll_into_view_if_needed()
        await asyncio.sleep(0.5)

        # Check if a CAPTCHA / Turnstile iframe is visible near the button
        captcha_iframe = page.locator(CAPTCHA_IFRAME_SELECTOR)
        if await captcha_iframe.count() > 0:
            print("    [*] CAPTCHA detected on page, waiting for NopeCHA to solve...")
            await asyncio.sleep(6.0)

        await enter_btn.click()

        # Verify entry succeeded
        for _ in range(10):
            await asyncio.sleep(1.5)
            if await leave_btn.count() > 0 or await page.locator("text=You have entered this raffle").is_visible():
                print(f"    [+] Successfully joined raffle: {url}")
                return True

        print(f"    [?] Clicked enter on {url}, moving on after timeout.")
        return False

    except Exception as e:
        print(f"    [!] Error on {url}: {e}")
        return False


async def main():
    ext_path = setup_nopecha_extension(NOPECHA_API_KEY, EXTENSION_DIR)

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(USER_DATA_DIR),
            headless=False,
            ignore_default_args=["--enable-automation"],
            args=[
                f"--disable-extensions-except={ext_path}",
                f"--load-extension={ext_path}",
                "--disable-blink-features=AutomationControlled",
                "--disable-session-crashed-bubble",
            ],
        )

        # Let Chromium and the NopeCHA extension finish initializing tabs
        await asyncio.sleep(1.5)

        # Open a fresh page and close any leftover startup tabs to avoid detached frame errors
        page = await context.new_page()
        for old_page in context.pages:
            if old_page != page:
                try:
                    await old_page.close()
                except Exception:
                    pass

        print(f"[*] Navigating to {RAFFLES_URL} ...")
        await safe_goto(page, RAFFLES_URL)
        await asyncio.sleep(3)

        login_btn = page.locator("a[href*='/login'], .sits-login")
        if await login_btn.count() > 0 and await login_btn.first.is_visible():
            print("\n[!] You are not logged in to Scrap.TF.")
            print("[!] Please sign in through Steam in the opened browser window.")
            await asyncio.to_thread(
                input,
                "[!] Press ENTER in this terminal once you are logged in and on https://scrap.tf/raffles ... ",
            )

            try:
                await page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass

            if not page.url.rstrip("/").endswith("/raffles"):
                await safe_goto(page, RAFFLES_URL)

            await asyncio.sleep(2)

        await load_all_raffles(page)
        unentered_urls = await scrape_unentered_raffles(page)

        # Seed a queue and seen-set so new raffles can be appended over time.
        queue = asyncio.Queue()
        seen = set()
        for url in unentered_urls:
            seen.add(url)
            await queue.put(url)

        if not unentered_urls:
            print("[+] No unentered raffles yet — waiting for new raffles every 30 minutes...")

        # Refresh loop opens its own tab each cycle, so it never interrupts joining.
        stop_event = asyncio.Event()
        refresh_task = asyncio.create_task(refresh_loop(context, queue, seen, stop_event))

        joined_count = 0
        processed = 0

        try:
            while True:
                # Blocks until a raffle is available (initial batch or refresh loop).
                raffle_url = await queue.get()
                processed += 1
                success = await join_raffle(page, raffle_url, processed)
                if success:
                    joined_count += 1
                    delay = random.uniform(MIN_DELAY, MAX_DELAY)
                    print(f"    [*] Waiting {delay:.2f}s before next raffle...")
                    await asyncio.sleep(delay)
                else:
                    await asyncio.sleep(2.0)
        finally:
            stop_event.set()
            refresh_task.cancel()
            try:
                await refresh_task
            except asyncio.CancelledError:
                pass
            print(f"\n[+] Stopped. Joined {joined_count} raffle(s) total.")


if __name__ == "__main__":
    asyncio.run(main()) 
