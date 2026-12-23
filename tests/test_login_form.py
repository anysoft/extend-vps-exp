"""Offline tests of the login form in a real Playwright browser."""

import asyncio
import os
import unittest
from unittest.mock import patch

from playwright.async_api import Error as PlaywrightError, async_playwright

import main


class LoginFormTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        playwright = await async_playwright().start()
        self.addAsyncCleanup(playwright.stop)
        firefox = os.getenv('PLAYWRIGHT_FIREFOX_EXECUTABLE_PATH')
        engine = playwright.firefox if firefox else playwright.chromium
        executable = firefox or os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH')
        try:
            browser = await engine.launch(executable_path=executable)
        except PlaywrightError as exc:
            if not executable and "Executable doesn't exist" in str(exc):
                self.skipTest('Install Playwright Chromium or set PLAYWRIGHT_FIREFOX_EXECUTABLE_PATH to Camoucat')
            raise
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page(offline=True)
        # Use fragment navigation so Firefox can also run with networking disabled.
        await self.page.set_content("""
            <form id="other"><input name="cf-turnstile-response" value="unrelated"></form>
            <form id="login_area">
                <input id="memberid"><input type="password" id="user_password">
                <div id="turnstile-widget"><input type="hidden" name="cf-turnstile-response"></div>
                <div id="turnstile-error" class="errorMessage"></div>
                <input id="login-submit" type="submit" name="action_user_login" value="ログインする">
            </form>
            <output id="submissions"></output>
            <script>
                const response = document.querySelector('#turnstile-widget input');
                function record(valid) {
                    document.querySelector('#submissions').textContent += valid ? 'ok' : 'invalid';
                }
                location.hash = '/xapanel/login/xvps/';
                function advance() { location.hash = '/xapanel/xvps/index'; }
                document.querySelector('#login_area').onsubmit = event => {
                    event.preventDefault();
                    record(Boolean(response.value));
                    advance();
                };
            </script>
        """)
        await self.page.wait_for_url('**/xapanel/login/xvps/', timeout=3000)
        self.response = self.page.locator('#turnstile-widget input')
        self.submissions = self.page.locator('#submissions')

    async def test_only_current_widget_in_password_form_counts(self):
        await self.response.evaluate("""el => {
            const stale = el.cloneNode();
            stale.value = 'old';
            document.querySelector('#login_area').prepend(stale);
        }""")
        self.assertEqual(await main.login_turnstile_state(self.page), 'pending')
        await self.response.evaluate("el => el.value = 'complete'")
        self.assertEqual(await main.login_turnstile_state(self.page), 'ready')
        await self.response.evaluate("el => el.disabled = true")
        self.assertEqual(await main.login_turnstile_state(self.page), 'pending')

    async def test_error_visibility_and_widget_loading(self):
        await self.response.evaluate("el => el.value = 'old'")
        error = self.page.locator('#turnstile-error')
        await error.evaluate("el => el.textContent = 'セキュリティチェックの有効期限が切れました。'")
        self.assertEqual(await main.login_turnstile_state(self.page), 'expired')
        await error.evaluate('el => el.hidden = true')
        self.assertEqual(await main.login_turnstile_state(self.page), 'ready')
        await self.response.evaluate('el => el.remove()')
        self.assertEqual(await main.login_turnstile_state(self.page), 'loading')
        await self.page.locator('#turnstile-widget, #turnstile-error').evaluate_all(
            'elements => elements.forEach(el => el.remove())'
        )
        self.assertEqual(await main.login_turnstile_state(self.page), 'absent')

    async def test_explicit_security_failure_takes_priority_over_old_response(self):
        await self.response.evaluate("el => el.value = 'old'")
        error = self.page.locator('#turnstile-error')
        await error.evaluate("""el => {
            el.textContent = 'セキュリティチェックに失敗しました。ページを再読み込みするか、別のブラウザでお試しください。';
        }""")
        self.assertEqual(await main.login_turnstile_state(self.page), 'reload_suggested')
        with self.assertRaisesRegex(main.LoginStoppedError, '安全检查失败.*未提交账号密码'):
            await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=3)
        self.assertEqual(await self.submissions.text_content(), '')
        self.assertEqual(await self.page.locator('#user_password').input_value(), '')
        await error.evaluate('el => el.hidden = true')
        self.assertEqual(await main.login_turnstile_state(self.page), 'ready')

    async def test_site_requested_refresh_recovers_before_filling_credentials(self):
        await self.page.locator('#turnstile-error').evaluate(
            "el => el.textContent = 'セキュリティチェックに失敗しました。ページを再読み込みするか、別のブラウザでお試しください。'"
        )

        async def reopen(url, **kwargs):
            self.assertEqual(await self.page.locator('#memberid').input_value(), '')
            self.assertEqual(await self.page.locator('#user_password').input_value(), '')
            await self.page.add_script_tag(content="""
                document.querySelector('#turnstile-error').textContent = '';
                setTimeout(() => response.value = 'complete', 100);
            """)

        with (
            patch.object(main, 'LOGIN_URL', self.page.url),
            patch.object(main, 'LOGIN_REFRESH_DELAYS', (0, 0)),
            patch.object(self.page, 'goto', side_effect=reopen) as go,
        ):
            await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=5)
        go.assert_awaited_once()
        self.assertEqual(await self.submissions.text_content(), 'ok')

    async def test_security_failure_after_click_stops_without_second_submit(self):
        await self.page.add_script_tag(content="""
            response.value = 'complete';
            document.querySelector('#login_area').onsubmit = event => {
                event.preventDefault();
                record(true);
                document.querySelector('#turnstile-error').textContent = 'セキュリティチェックに失敗しました。';
            };
        """)
        with self.assertRaisesRegex(main.LoginStoppedError, '安全检查失败.*已停止重复提交'):
            await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=3)
        self.assertEqual(await self.submissions.text_content(), 'ok')

    async def test_delayed_response_submits_once(self):
        await self.page.add_script_tag(content="setTimeout(() => response.value = 'complete', 300)")
        with patch.object(main, 'ClickSolver') as solver:
            await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=5)
        solver.assert_not_called()
        self.assertEqual(await self.submissions.text_content(), 'ok')

    async def test_recheck_while_filling_and_wait_for_queued_submit_after_click(self):
        await self.page.add_script_tag(content="""
            response.value = 'initial';
            document.querySelector('#user_password').oninput = () => {
                response.value = '';
                setTimeout(() => response.value = 'fresh', 300);
            };
            document.querySelector('#login_area').onsubmit = event => {
                event.preventDefault();
                record(response.value === 'fresh');
                document.querySelector('#turnstile-error').textContent = '完了すると自動で送信されます。';
                setTimeout(advance, 500);
            };
        """)
        await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=5)
        self.assertEqual(await self.submissions.text_content(), 'ok')
        self.assertIn('/xapanel/xvps/index', self.page.url)

    async def test_password_rejected_after_submit_is_not_retried(self):
        await self.page.add_script_tag(content="""
            response.value = 'complete';
            document.querySelector('#login_area').onsubmit = event => {
                event.preventDefault();
                record(true);
                const error = document.createElement('div');
                error.className = 'errorMessage';
                error.textContent = 'パスワードが正しくありません';
                event.target.append(error);
            };
        """)
        with self.assertRaisesRegex(main.LoginRejectedError, '密码校验失败'):
            await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=5)
        self.assertEqual(await self.submissions.text_content(), 'ok')

    async def test_queued_auto_submit_waits_for_navigation_without_clicking(self):
        await self.page.locator('#turnstile-error').evaluate(
            "el => el.textContent = 'セキュリティチェックの完了をお待ちください。完了すると自動で送信されます。'"
        )
        self.assertEqual(await main.login_turnstile_state(self.page), 'auto_submit')
        await self.page.add_script_tag(content='setTimeout(advance, 300)')
        await asyncio.wait_for(main.submit_primary_login(self.page, 'user', 'password'), timeout=5)
        self.assertIn('/xapanel/xvps/index', self.page.url)
        self.assertEqual(await self.submissions.text_content(), '')
