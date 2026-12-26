"""Findings of the overall app check of December 2026, one test each.

The check opened every page with twelve mixtures. No page failed, but three texts
were out of date after the Reservoir Oil page and the fitted kij arrived, and
result cards cut off digits and units on a normal laptop window.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright
from streamlit.testing.v1 import AppTest

from tools.browser_walk import _browser_executable, streamlit_server

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "src" / "pvt_phase_simulator_ui"

CUT_CARDS = """() => [...document.querySelectorAll('[data-testid="stMetric"] p')]
    .filter(p => p.scrollWidth > p.clientWidth + 1
        || getComputedStyle(p).textOverflow === 'ellipsis')
    .map(p => p.innerText)"""


def test_overview_names_every_calculation_and_denies_none_that_exists() -> None:
    app = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=60).run()
    assert not app.exception
    texts = [item.value for item in app.markdown]
    supported = next(text for text in texts if "Supported calculations." in text)
    assert "**Reservoir Oil**" in supported and "**Second Model**" in supported
    limits = next(text for text in texts if "Known limitations." in text)
    # The Reservoir Oil page has C7+ groups, a CCE and a separator test.
    for present in ("CCE", "separator", "pseudocomponents"):
        assert present not in limits
    for missing in ("gas condensates", "CVD", "viscosity"):
        assert missing in limits


def test_the_validation_page_limits_its_kij_statement_to_itself() -> None:
    page = AppTest.from_file(ROOT / "streamlit_app.py", default_timeout=60).run()
    page.switch_page(str(UI / "pages" / "validation.py")).run()
    assert not page.exception
    note = next(item.value for item in page.info if "76 measured VLE" in item.value)
    assert "The predictions on this page use kij = 0" in note


def test_the_report_speaks_only_about_itself() -> None:
    source = (UI / "reports.py").read_text(encoding="utf-8")
    assert "This report covers one mixture of the listed components." in source
    assert "separator trains, pseudocomponents" not in source


@pytest.fixture(scope="module")
def page(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Page]:
    log = Path(tmp_path_factory.mktemp("cards")) / "streamlit.log"
    with streamlit_server(log) as url, sync_playwright() as playwright:
        options: dict[str, object] = {"headless": True}
        executable = _browser_executable()
        if executable:
            options["executable_path"] = executable
        browser = playwright.chromium.launch(**options)
        page = browser.new_page(viewport={"width": 1024, "height": 900})
        page.set_default_timeout(120_000)
        page.goto(url, wait_until="domcontentloaded")
        page.get_by_role("button", name="RUN FLASH").click()
        page.get_by_text("Vapor fraction", exact=True).wait_for()
        try:
            yield page
        finally:
            browser.close()


def test_no_result_card_is_cut_off_in_a_small_window(page: Page) -> None:
    assert page.locator('[data-testid="stMetric"]').count() == 8
    page.wait_for_timeout(500)
    assert page.evaluate(CUT_CARDS) == []
