import os
import time

import pytest

from reflexio_agent.interfaces import web


@pytest.mark.unit
def test_eligibility_deadline_survives_relaunch(tmp_path):
    started = time.time()
    deadline = web.star_prompt_after(tmp_path)
    assert started - 1 <= deadline - 7 * 86400 <= time.time()
    first_launch = tmp_path / "first-desktop-launch"
    six_days_ago = started - 6 * 86400
    os.utime(first_launch, (six_days_ago, six_days_ago))
    assert abs(web.star_prompt_after(tmp_path) - (started + 86400)) < 1


@pytest.mark.unit
def test_marker_failure_disables_only_the_invitation(tmp_path):
    assert web.star_prompt_after(tmp_path / "missing-parent") == 0


@pytest.mark.unit
def test_unreadable_marker_disables_only_the_invitation(tmp_path):
    # A marker that exists but cannot be inspected (a dangling link) must not raise.
    (tmp_path / "first-desktop-launch").symlink_to(tmp_path / "missing-target")
    assert web.star_prompt_after(tmp_path) == 0
