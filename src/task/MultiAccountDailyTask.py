import re

from ok import Box
from ok.task.exceptions import WaitFailedException
from src.task.DailyTask import DailyTask
from src.task.WWOneTimeTask import WWOneTimeTask
from src.task.BaseCombatTask import BaseCombatTask
from src.task.BaseWWTask import LOGIN_TEXTS
from src.task.task_icons import task_icon

account_pattern = re.compile(r'\*\*\*\*')
CONTINUE_PROMPT_PATTERN = re.compile(
    r'点击(?:任意)?空白处(?:继续|关闭)|點擊(?:任意)?空白處(?:繼續|關閉)|'
    r'(?:click|tap)\s+(?:anywhere|(?:the\s+)?blank\s+(?:area|space))\s+to\s+(?:continue|close)|'
    r'(?:click|tap)\s+to\s+continue',
    re.IGNORECASE,
)
PER_ACCOUNT_CONFIGURATION = 'Per-account Configuration'
ACCOUNT_CONFIGURATION = 'Account Configuration'


def normalize_account_name(account):
    if not account:
        return account
    return account.lower().replace('0', 'o').replace('.con', '.com')


class MultiAccountDailyTask(WWOneTimeTask, BaseCombatTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "👥 Multi Account Daily Task"
        self.icon = task_icon('multi-account')
        self.group_name = 'Multi-account'
        self.group_icon = task_icon('multi-account')
        self.description = "Automatically switch accounts and run Daily Task for each account"
        self.add_exit_after_config()
        self.default_config[PER_ACCOUNT_CONFIGURATION] = False
        self.config_description.update({
            PER_ACCOUNT_CONFIGURATION: 'Configure tasks separately for each account. When disabled, run the original multi-account daily task.',
            ACCOUNT_CONFIGURATION: 'Edit account order, enabled accounts, tasks and task settings.',
        })
        self.config_type.update({
            PER_ACCOUNT_CONFIGURATION: {'sub_configs': {True: [ACCOUNT_CONFIGURATION]}},
            ACCOUNT_CONFIGURATION: {
                'type': 'button', 'text': 'Configure Accounts', 'callback': self.configure_accounts,
            },
        })
        self.done_set = set()
        self.all_accounts = set()

    def _mark_done(self, account):
        normalized = normalize_account_name(account)
        if normalized:
            self.done_set.add(normalized)

    def _is_done(self, account):
        return normalize_account_name(account) in self.done_set

    def _same_account(self, left, right):
        return normalize_account_name(left) == normalize_account_name(right)

    def run(self):
        if self.config.get(PER_ACCOUNT_CONFIGURATION, False):
            # Import lazily: the configured runner inherits the shared login helpers.
            from src.task.MultiAccountConfigTask import MultiAccountConfigTask
            return self.run_task_by_class(MultiAccountConfigTask)
        WWOneTimeTask.run(self)
        self.done_set.clear()
        self.all_accounts.clear()

        self.run_task_by_class(DailyTask)
        self.ensure_main(time_out=100)
        self._switch_to_login()
        detected = self._detect_current_account_from_login()
        self._mark_done(detected)

        self.info_set('Completed', self.done_set)

        while next_account := self._select_and_login_account():
            self.info_set('Completed', self.done_set)
            self.run_task_by_class(DailyTask)
            self._mark_done(next_account)
            self.ensure_main(time_out=100)
            self._switch_to_login()

    def configure_accounts(self):
        # Config button callbacks run on the Qt thread; game work stays in run().
        from PySide6.QtWidgets import QApplication
        from src.gui.MultiAccountConfigDialog import MultiAccountConfigDialog

        dialog = MultiAccountConfigDialog(QApplication.activeWindow(), self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _click_center_offset(self, offset_x, offset_y, after_sleep=0.5):
        h, w = self.frame.shape[:2]
        rel_x = 0.5 + offset_x / w
        rel_y = 0.5 + offset_y / h
        self.click_relative(rel_x, rel_y, after_sleep=after_sleep)

    def _dismiss_continue_prompt(self):
        prompt_box = self.box_of_screen(0.22, 0.82, 0.78, 0.96, hcenter=True, vcenter=True, name='continue_prompt')
        matches = self.ocr(box=prompt_box, match=CONTINUE_PROMPT_PATTERN)
        if not matches:
            return False
        self.log_info(self.tr('Dismissing continue prompt before switching account'))
        self.click(matches[0], after_sleep=1)
        return True

    def _open_esc_menu(self):
        max_attempts = 3
        for attempt in range(max_attempts):
            if self.find_one('esc_setting'):
                return True
            self.handle_monthly_card()
            self.send_key('esc', after_sleep=1.5)
            if self.wait_feature('esc_setting', time_out=10, raise_if_not_found=False):
                return True
            if attempt == max_attempts - 1:
                break
            if self.handle_monthly_card():
                continue
            if not self.in_team_and_world():
                if self.do_find_account_drop_down():
                    return False
                if self._dismiss_continue_prompt():
                    self.wait_in_team_and_world(time_out=10, raise_if_not_found=False)
                    continue
                self.wait_in_team_and_world(time_out=10, raise_if_not_found=False, esc=True)
        raise WaitFailedException(self.tr('Failed to open ESC menu'))

    def _switch_to_login(self):
        self.log_info(self.tr('Switching back to login screen'))
        if self._open_esc_menu():
            for attempt in range(2):
                self.click_relative(0.04, 0.96, after_sleep=1)
                if self.click_confirm(timeout=10):
                    break
                if not self.find_one('esc_setting'):
                    break
                if attempt == 1:
                    raise WaitFailedException(self.tr('Failed to confirm logout'))
        self._wait_for_login_screen()
        self.log_info(self.tr('Back at login screen'))

    def _wait_for_login_screen(self):
        self.wait_until(self.do_find_account_drop_down,
                        time_out=60, settle_time=2, raise_if_not_found=True)

    def _detect_current_account_from_login(self):
        texts = self.ocr(match=account_pattern)
        if texts:
            self.log_info(self.tr('Current account: {account}').format(account=texts[0]))
            return texts[0].name
        return None

    def _click_account_in_list(self):
        accounts = self.ocr(match=account_pattern)
        next_account = None
        for account in accounts:
            self.all_accounts.add(normalize_account_name(account.name))
            self.info_set('All Accounts', self.all_accounts)
            if next_account is None and not self._is_done(account.name):
                next_account = account.name
                self.log_info(self.tr('Click target account: {name} at box ({x},{y}) {w}x{h}').format(
                    name=account.name,
                    x=getattr(account, 'x', 0), y=getattr(account, 'y', 0),
                    w=getattr(account, 'width', 0), h=getattr(account, 'height', 0)))
                self.click(account, down_time=0.1)
                self.sleep(1.5)
        self.log_info(self.tr('Click next account: {account}').format(account=next_account))
        return next_account

    def _select_account_by_keyboard(self):
        """键盘 fallback：用上下箭头 + 回车选择目标账号"""
        accounts = self.ocr(match=account_pattern)
        if not accounts:
            return None

        target_index = None
        target_name = None
        for idx, account in enumerate(accounts):
            name = account.name
            self.all_accounts.add(normalize_account_name(name))
            if target_index is None and not self._is_done(name):
                target_index = idx
                target_name = name

        if target_index is None:
            self.log_info(self.tr('No pending account found for keyboard selection'))
            return None

        self.log_info(self.tr('Keyboard selecting account {name} at index {idx}/{total}').format(
            name=target_name, idx=target_index, total=len(accounts)))

        for i in range(target_index):
            self.send_key('down', after_sleep=0.12)
        self.send_key('enter', after_sleep=1.5)
        return target_name

    def _select_and_login_account(self):
        current_account = None
        max_retries = 5
        for attempt in range(1, max_retries + 1):
            self.sleep(1)
            drop_down = self.find_account_drop_down()
            if drop_down:
                self.click(drop_down, after_sleep=2)
            if self.do_find_account_drop_down():
                self.log_error(self.tr('click drop down no effect'))
                self.screenshot('multi')
                continue
            # 点击目标账号，失败则键盘 fallback
            account = self.wait_until(
                lambda: self._click_account_in_list(),
                time_out=10, raise_if_not_found=False,
            )
            if not account:
                # _click_account_in_list() returns None once every account the login
                # screen offers is already in done_set.  That is the normal end of a
                # multi-account sweep, so let run()'s while loop stop instead of
                # raising and failing the whole run after the work is already done.
                if self.all_accounts and all(self._is_done(name) for name in self.all_accounts):
                    self.log_info(self.tr('No remaining account to run; finishing multi-account daily task'))
                    return None
                account = self._select_account_by_keyboard()
                if not account:
                    # Nothing readable in the account list: keep the original failure signal.
                    raise WaitFailedException()

            self.sleep(1.5)
            current_account = self._detect_current_account_from_login()
            self.log_info(self.tr('Selected account: {selected}, displayed account: {displayed}').format(
                selected=account, displayed=current_account))
            if self._same_account(account, current_account):
                self.log_info(self.tr('Confirmed selected account: {account}').format(account=account))
                break
            if attempt < max_retries:
                self.log_info(self.tr('Account display does not match, retrying ({attempt}/{max_retries})').format(
                    attempt=attempt, max_retries=max_retries))
            else:
                self.log_error(self.tr(
                    'Account selection failed after {max_retries} retries; {account} is still not displayed. Continuing login attempt'
                ).format(max_retries=max_retries, account=account))
                raise Exception(self.tr('Failed to switch account'))

        if current_account is None:
            raise WaitFailedException()

        self._click_login_button()
        self.logged_in = False

        self.ensure_main(time_out=180)
        self.log_info(self.tr('Login successful'))
        return current_account

    def _click_login_button(self):
        self.sleep(4)
        texts = self.ocr()
        login_btn = self.find_boxes(texts, boundary=self.box_of_screen(0.3, 0.3, 0.7, 0.8),
                                    match=LOGIN_TEXTS)
        if login_btn:
            self.click(login_btn, after_sleep=3)
        else:
            self.click_relative(0.5, 0.568, hcenter=True, vcenter=True, after_sleep=3)

    def find_account_drop_down(self):
        return self.wait_until(self.do_find_account_drop_down, time_out=60, settle_time=2, raise_if_not_found=True)

    def do_find_account_drop_down(self) -> Box | None:
        texts = self.ocr()
        account_boxes = self.find_boxes(texts, account_pattern)
        login_boxes = self.find_boxes(texts, LOGIN_TEXTS)
        if len(account_boxes) == 1 and login_boxes:
            return account_boxes[0]
        return None


from ok import run_task
from config import config

if __name__ == "__main__":
    run_task(config, task=MultiAccountDailyTask, debug=True)
