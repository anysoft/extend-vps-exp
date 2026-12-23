import json
import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import main


class FakeLocator:
    def __init__(self, visible=False, checked=False):
        self.visible = visible
        self.checked = checked
        self.check_calls = 0

    @property
    def first(self):
        return self

    async def is_visible(self, timeout=None):
        return self.visible

    async def wait_for(self, state=None, timeout=None):
        return None

    async def is_checked(self):
        return self.checked

    async def check(self, force=False, timeout=None):
        self.check_calls += 1
        self.checked = True

    async def evaluate(self, script):
        self.checked = True


class FakePage:
    def __init__(self, url, checkbox=None):
        self.url = url
        self.checkbox = checkbox or FakeLocator()
        self.goto_calls = []

    def locator(self, selector):
        if selector == main.OTP_REMEMBER_DEVICE_SELECTOR:
            return self.checkbox
        return FakeLocator()

    async def goto(self, url, **kwargs):
        self.goto_calls.append(url)
        self.url = url


class FakeContext:
    async def storage_state(self):
        return {
            'cookies': [
                {
                    'name': 'trusted_device',
                    'value': 'trusted',
                    'domain': '.secure.xserver.ne.jp',
                    'path': '/',
                    'expires': time.time() + 30 * 24 * 60 * 60,
                },
                {
                    'name': 'login_session',
                    'value': 'session',
                    'domain': 'secure.xserver.ne.jp',
                    'path': '/',
                    'expires': -1,
                },
                {
                    'name': 'unrelated',
                    'value': 'other',
                    'domain': '.example.com',
                    'path': '/',
                    'expires': time.time() + 30 * 24 * 60 * 60,
                },
            ],
            'origins': [{'origin': 'https://secure.xserver.ne.jp', 'localStorage': []}],
        }


class LoginFlowTests(unittest.IsolatedAsyncioTestCase):
    def rejection_page(self, message):
        page = MagicMock()
        page.url = main.LOGIN_URL
        page.locator.return_value.all_inner_texts = AsyncMock(return_value=[message])
        return page

    async def test_locked_account_stops_before_credentials_or_solver(self):
        page = self.rejection_page('アカウントを一時的にロックしました。24時間後に解除されます')
        with patch.object(main, 'ensure_login_turnstile', new=AsyncMock()) as verify:
            with self.assertRaisesRegex(main.LoginRejectedError, '24 小时'):
                await main.submit_primary_login(page, 'user', 'password')
        verify.assert_not_awaited()
        page.locator.return_value.fill.assert_not_called()

    async def test_password_error_after_click_prevents_dom_fallback_and_retries(self):
        page = self.rejection_page('メールアドレスまたはパスワードが正しくありません')
        button = MagicMock()
        button.click = AsyncMock()
        button.evaluate = AsyncMock()
        with self.assertRaisesRegex(main.LoginRejectedError, '密码校验失败'):
            await main.click_submit_resiliently(
                button, 'Primary login button',
                success_check=lambda: main.is_login_transition_started(page),
            )
        button.click.assert_awaited_once()
        button.evaluate.assert_not_awaited()

    async def test_browser_retry_does_not_retry_login_rejection(self):
        operation = AsyncMock(side_effect=main.LoginRejectedError('locked'))
        with self.assertRaises(main.LoginRejectedError):
            await main.retry_browser_operation(operation, 'dashboard')
        operation.assert_awaited_once()

    async def test_dashboard_recovery_does_not_swallow_login_rejection(self):
        page = self.rejection_page('アカウントをロックしました')
        with (
            patch.object(main, 'safe_is_visible', new=AsyncMock(return_value=False)),
            patch.object(main, 'goto_with_retries', new=AsyncMock()) as goto,
        ):
            page.locator.return_value.first.is_visible = AsyncMock(return_value=False)
            with self.assertRaises(main.LoginRejectedError):
                await main.ensure_dashboard_loaded(page, '', 'user', 'password')
        goto.assert_not_awaited()

    async def test_empty_error_message_allows_login(self):
        await main.raise_if_login_rejected(self.rejection_page('  '))

    def login_page(self, state):
        page = self.rejection_page('')
        page.is_closed.return_value = False
        page.goto = AsyncMock()
        page.evaluate = AsyncMock(return_value=state)
        page.locator.return_value.fill = AsyncMock()
        page.locator.return_value.click = AsyncMock()
        return page

    async def test_login_without_widget_does_not_invoke_solver(self):
        page = self.login_page('absent')
        with patch.object(main, 'ClickSolver') as solver:
            self.assertEqual(await main.ensure_login_turnstile(page), 'absent')
        solver.assert_not_called()

    async def test_already_verified_widget_does_not_invoke_solver(self):
        page = self.login_page('ready')
        with patch.object(main, 'ClickSolver') as solver:
            self.assertEqual(await main.ensure_login_turnstile(page), 'ready')
        solver.assert_not_called()

    async def test_auto_verification_during_widget_reload(self):
        page = self.login_page('loading')
        page.evaluate.side_effect = ['loading', 'pending', 'absent', 'ready']
        with patch.object(main, 'ClickSolver') as solver, patch.object(main.asyncio, 'sleep', new=AsyncMock()):
            self.assertEqual(await main.ensure_login_turnstile(page), 'ready')
        solver.assert_not_called()

    async def test_solver_error_with_valid_token_still_allows_login(self):
        page = self.login_page('pending')
        page.evaluate.side_effect = ['pending', 'ready']
        solver = AsyncMock()
        solver.solve_captcha.side_effect = RuntimeError('success element missing')
        manager = AsyncMock()
        manager.__aenter__.return_value = solver
        with (
            patch.object(main, 'ClickSolver', return_value=manager),
            patch.object(main, 'LOGIN_TURNSTILE_GRACE_SECONDS', 0),
        ):
            self.assertEqual(await main.ensure_login_turnstile(page), 'ready')
        solver.solve_captcha.assert_awaited_once()

    async def test_solver_success_without_token_is_rejected(self):
        page = self.login_page('pending')
        manager = AsyncMock()
        with (
            patch.object(main, 'ClickSolver', return_value=manager),
            patch.object(main, 'LOGIN_TURNSTILE_GRACE_SECONDS', 0),
        ):
            with self.assertRaisesRegex(main.LoginStoppedError, '未收到验证结果'):
                await main.ensure_login_turnstile(page, timeout_ms=100)
        manager.__aenter__.return_value.solve_captcha.assert_awaited_once()

    async def test_token_arriving_during_checkbox_wait_cancels_and_cleans_solver(self):
        page = self.login_page('pending')
        verified = asyncio.Event()
        cancelled = asyncio.Event()

        async def completed(page):
            return 'ready' if verified.is_set() else 'pending'

        async def solve(**kwargs):
            verified.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        solver = AsyncMock()
        solver.solve_captcha.side_effect = solve
        manager = AsyncMock()
        manager.__aenter__.return_value = solver

        async def cleanup(*args):
            self.assertTrue(cancelled.is_set())
            return False

        manager.__aexit__.side_effect = cleanup
        with (
            patch.object(main, 'ClickSolver', return_value=manager),
            patch.object(main, 'login_turnstile_state', side_effect=completed),
            patch.object(main, 'LOGIN_TURNSTILE_GRACE_SECONDS', 0),
        ):
            await asyncio.wait_for(main.ensure_login_turnstile(page), timeout=2)
        manager.__aexit__.assert_awaited_once()

    async def test_failed_verification_prevents_login_click(self):
        page = self.login_page('load_failed')
        with patch.object(main, 'wait_for_login_entry_state', return_value='login_form'):
            with self.assertRaisesRegex(main.LoginStoppedError, '验证控件加载失败'):
                await main.submit_primary_login(page, 'test', 'test')
        page.locator.return_value.click.assert_not_awaited()

    async def test_explicit_security_failure_cancels_work_and_stops_outer_retries(self):
        page = self.login_page('pending')
        cancelled = asyncio.Event()

        async def interaction(_):
            page.evaluate.return_value = 'verification_failed'
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with (
            patch.object(main, 'LOGIN_TURNSTILE_GRACE_SECONDS', 0),
            patch.object(main, 'run_login_solver', side_effect=interaction) as task,
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form') as entry,
        ):
            with self.assertRaisesRegex(main.LoginStoppedError, '安全检查失败.*未提交账号密码'):
                await asyncio.wait_for(main.retry_browser_operation(
                    lambda: main.submit_primary_login(page, 'test', 'test'), 'dashboard'
                ), timeout=2)
        entry.assert_awaited_once()
        task.assert_awaited_once()
        self.assertTrue(cancelled.is_set())
        page.locator.return_value.fill.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_security_failure_after_queued_submit_never_clicks(self):
        page = self.login_page('auto_submit')
        page.evaluate.side_effect = ['auto_submit', 'verification_failed']
        with patch.object(main, 'wait_for_login_entry_state', return_value='login_form'):
            with self.assertRaisesRegex(main.LoginStoppedError, '安全检查失败.*已停止重复提交'):
                await main.submit_primary_login(page, 'test', 'test')
        page.locator.return_value.click.assert_not_awaited()

    async def test_refresh_twice_then_only_one_login_submission(self):
        page = self.login_page('reload_suggested')
        page.evaluate.side_effect = ['reload_suggested', 'reload_suggested', True] * 2 + ['pending', 'ready', 'ready', True]

        async def submitted(**kwargs):
            page.url = main.DASHBOARD_URL

        page.locator.return_value.click.side_effect = submitted
        with (
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form'),
            patch.object(main.asyncio, 'sleep', new=AsyncMock()) as sleep,
            patch.object(main, 'LOGIN_TURNSTILE_GRACE_SECONDS', 0),
            patch.object(main, 'run_login_solver') as task,
        ):
            await main.submit_primary_login(page, 'test', 'test')
        self.assertEqual(page.goto.await_count, 2)
        for call in page.goto.await_args_list:
            self.assertEqual(call.args, (main.LOGIN_URL,))
        self.assertEqual([call.args[0] for call in sleep.await_args_list[:2]], [2, 4])
        self.assertEqual(page.locator.return_value.fill.await_count, 2)
        page.locator.return_value.click.assert_awaited_once()
        task.assert_called_once_with(page)

    async def test_pending_gets_three_independent_verification_rounds(self):
        page = self.login_page('pending')
        page.evaluate.return_value = True
        with (
            patch.object(main, 'login_turnstile_state', return_value='pending'),
            patch.object(main, 'LOGIN_REFRESH_DELAYS', (0, 0)),
            patch.object(main, 'LOGIN_TURNSTILE_TIMEOUT_MS', 100),
            patch.object(main, 'LOGIN_TURNSTILE_GRACE_SECONDS', 0),
            patch.object(main, 'run_login_solver') as task,
            self.assertRaises(main.LoginVerificationTimeout),
        ):
            await main.check_login_before_fill(page)
        self.assertEqual(task.await_count, 3)
        self.assertEqual(page.goto.await_count, 2)
        page.locator.return_value.fill.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_refresh_budget_is_not_multiplied_by_browser_recovery(self):
        page = self.login_page('reload_suggested')
        page.locator.return_value.first.is_visible = AsyncMock(return_value=False)
        with (
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form'),
            patch.object(main, 'safe_is_visible', return_value=False),
            patch.object(main.asyncio, 'sleep', new=AsyncMock()),
        ):
            with self.assertRaisesRegex(main.LoginStoppedError, '已刷新登录页 2 次.*未提交账号密码'):
                await main.retry_browser_operation(
                    lambda: main.ensure_dashboard_loaded(page, '', 'test', 'test'), 'dashboard'
                )
        self.assertEqual(page.goto.await_count, 2)
        page.locator.return_value.fill.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_refresh_aborted_if_user_is_locked_during_delay(self):
        page = self.login_page('reload_suggested')

        async def locked(_):
            page.locator.return_value.all_inner_texts.return_value = ['アカウントをロックしました']

        with (
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form'),
            patch.object(main.asyncio, 'sleep', side_effect=locked),
        ):
            with self.assertRaises(main.LoginRejectedError):
                await main.submit_primary_login(page, 'test', 'test')
        page.goto.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_queued_form_during_refresh_delay_is_left_alone(self):
        page = self.login_page('reload_suggested')
        page.evaluate.side_effect = ['reload_suggested', 'auto_submit', 'auto_submit']
        with (
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form'),
            patch.object(main.asyncio, 'sleep', new=AsyncMock()),
            patch.object(main, 'wait_for_primary_login') as wait,
        ):
            await main.submit_primary_login(page, 'test', 'test')
        wait.assert_awaited_once_with(page, auto_submit=True)
        page.goto.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_refresh_not_allowed_once_credentials_are_filled(self):
        page = self.login_page('ready')
        page.evaluate.side_effect = ['ready', 'reload_suggested']
        with patch.object(main, 'wait_for_login_entry_state', return_value='login_form'):
            with self.assertRaisesRegex(main.LoginStoppedError, '未提交账号密码'):
                await main.submit_primary_login(page, 'test', 'test')
        page.goto.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_expired_widget_cannot_use_an_old_response(self):
        page = self.login_page('expired')
        with self.assertRaisesRegex(main.LoginStoppedError, '已过期'):
            await main.ensure_login_turnstile(page, timeout_ms=0)

    async def test_reset_form_does_not_submit_empty_credentials(self):
        page = self.login_page('ready')
        page.evaluate.side_effect = ['ready', 'ready', False]
        with patch.object(main, 'wait_for_login_entry_state', return_value='login_form'):
            with self.assertRaisesRegex(main.LoginStoppedError, '缺少账号或密码'):
                await main.submit_primary_login(page, 'test', 'test')
        page.locator.return_value.click.assert_not_awaited()

    async def test_navigation_during_form_read_does_not_repeat_submit(self):
        page = self.login_page('ready')
        page.evaluate.side_effect = ['ready', 'ready', True, main.PlaywrightError('context destroyed')]

        async def advance(_):
            page.url = main.OTP_PATH

        with (
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form'),
            patch.object(main.asyncio, 'sleep', side_effect=advance),
        ):
            await main.submit_primary_login(page, 'test', 'test')
        page.locator.return_value.click.assert_awaited_once()

    async def test_uncertain_login_is_not_repeated_by_dashboard_recovery(self):
        page = self.login_page('ready')
        page.locator.return_value.first.is_visible = AsyncMock(return_value=False)
        page.locator.return_value.click.side_effect = main.PlaywrightError('click timeout')
        with (
            patch.object(main, 'safe_is_visible', return_value=False),
            patch.object(main, 'wait_for_login_entry_state', return_value='login_form'),
            patch.object(main, 'goto_with_retries') as goto,
        ):
            with self.assertRaisesRegex(main.LoginStoppedError, '已停止重复提交'):
                await main.retry_browser_operation(
                    lambda: main.ensure_dashboard_loaded(page, '', 'user', 'password'), 'dashboard'
                )
        page.locator.return_value.click.assert_awaited_once()
        goto.assert_not_awaited()

    async def test_queued_form_is_not_clicked_when_response_arrives(self):
        page = self.login_page('auto_submit')

        async def advance(_):
            page.url = main.DASHBOARD_URL
            return 'ready'

        with patch.object(main, 'wait_for_login_entry_state', return_value='login_form'):
            page.evaluate.side_effect = ['auto_submit', 'ready']
            with patch.object(main.asyncio, 'sleep', side_effect=advance):
                await main.submit_primary_login(page, 'test', 'test')
        page.locator.return_value.fill.assert_not_awaited()
        page.locator.return_value.click.assert_not_awaited()

    async def test_checks_remember_device_before_otp_submission(self):
        checkbox = FakeLocator(checked=False)
        page = FakePage('https://secure.xserver.ne.jp/xapanel/myaccount/twostepauth/index', checkbox)

        result = await main.enable_otp_remember_device(page)

        self.assertTrue(result)
        self.assertTrue(checkbox.checked)
        self.assertEqual(checkbox.check_calls, 1)

    async def test_detects_agreement_as_a_post_login_state(self):
        page = FakePage('https://secure.xserver.ne.jp/xapanel/myaccount/agreement/index')

        self.assertEqual(await main.detect_login_state(page), 'agreement')
        self.assertTrue(await main.is_login_transition_started(page))
        self.assertTrue(await main.is_otp_or_dashboard_transition_complete(page))

    async def test_redirects_agreement_page_to_dashboard(self):
        page = FakePage('https://secure.xserver.ne.jp/xapanel/myaccount/agreement/index')

        redirected = await main.redirect_agreement_to_dashboard(page)

        self.assertTrue(redirected)
        self.assertEqual(page.goto_calls, [main.DASHBOARD_URL])

    async def test_saves_only_persistent_xserver_cookies(self):
        original_auth_state_file = main.AUTH_STATE_FILE
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                main.AUTH_STATE_FILE = Path(temp_dir) / 'browser_state.json'

                await main.save_browser_auth_state(FakeContext())

                saved_state = json.loads(main.AUTH_STATE_FILE.read_text(encoding='utf-8'))
                self.assertEqual(
                    [cookie['name'] for cookie in saved_state['cookies']],
                    ['trusted_device'],
                )
                self.assertEqual(saved_state['origins'], [])
                self.assertEqual(main.AUTH_STATE_FILE.stat().st_mode & 0o777, 0o600)
        finally:
            main.AUTH_STATE_FILE = original_auth_state_file


if __name__ == '__main__':
    unittest.main()
