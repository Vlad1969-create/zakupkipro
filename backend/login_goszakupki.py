import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

SESSION_FILE = Path("goszakupki_state.json")


async def save_login_session():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"]
        )
        context = await browser.new_context(viewport={"width": 1440, "height": 900})
        page = await context.new_page()

        await page.goto("https://goszakupki.by", wait_until="domcontentloaded")
        print("\n🔑 Войдите в личный кабинет goszakupki.by в открывшемся окне браузера.")
        print("👉 После успешного входа вернитесь сюда и нажмите ENTER...")
        await asyncio.to_thread(input)

        await context.storage_state(path=str(SESSION_FILE))
        print(f"✅ Сессия сохранена в {SESSION_FILE.resolve()}")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(save_login_session())
