"""The tsd of a setup is read by a task of the server, one setup at a time.

The http mock in stall mode accepts the connection and never answers, so a read of it
lasts exactly the fetch timeout. A setup behind it waits that long for its turn.
"""

import json
import time

from helpers.server import setup_command
from helpers.tsd import write_tsd

TIMEOUT_S = 1.5


def statuses(instance, mark, test_id):
    messages = [json.loads(p) for _, _, p in instance.broker.since(mark, instance.test_log_topic)]
    return [m["test_status"] for m in messages if m["test_id"] == test_id]


def wait_for_status(instance, mark, test_id, timeout=10.0):
    """the statuses of the test once there is one. the error of a refused setup comes before
    its status, so a wait for the setup can end before the status is there"""
    deadline = time.monotonic() + timeout
    while statuses(instance, mark, test_id) == [] and time.monotonic() < deadline:
        time.sleep(0.05)
    return statuses(instance, mark, test_id)


def errors(instance, mark, test_id):
    """(text, seconds since the mark) of every error naming the test"""
    out = []
    for ts, _, payload in instance.broker.since(mark, instance.error_log_topic):
        try:
            body = json.loads(payload)
        except ValueError:
            continue
        if isinstance(body, dict) and "message" in body and body.get("session_id") == test_id:
            out.append((body["message"], ts - mark))
    return out


def stalled(instance, http_mock, tsd_path, test_id):
    """sends a setup whose read lasts the fetch timeout, without waiting for it"""
    mock = http_mock(directory=tsd_path.parent, mode="stall", seconds=30.0)
    return instance.send(setup_command(mock.url("tsd.json"), test_id, 3600))


def test_commands_are_handled_while_a_tsd_is_read(server, http_mock, tsd_path):
    instance = server(fetch_timeout_s=TIMEOUT_S)
    mark = stalled(instance, http_mock, tsd_path, "slow")
    start = instance.test_start("nosuchtest")
    message, seconds = instance.expect_error(start)
    assert "unknown test id" in message, message
    assert seconds < 1.0, f"the command waited {seconds:.2f} s"
    assert errors(instance, mark, "slow") == [], errors(instance, mark, "slow")

    instance.wait_for_setup(mark, "slow")
    assert "timed out reading the response" in errors(instance, mark, "slow")[0][0]


def test_setups_are_read_one_at_a_time_in_order(server, http_mock, tsd_path):
    instance = server(fetch_timeout_s=TIMEOUT_S)
    mark = stalled(instance, http_mock, tsd_path, "first")
    stalled(instance, http_mock, tsd_path, "second")
    instance.wait_for_setup(mark, "second", timeout=10.0)

    first = errors(instance, mark, "first")
    second = errors(instance, mark, "second")
    assert len(first) == 1 and len(second) == 1, (first, second)
    assert first[0][1] < second[0][1], (first, second)
    assert second[0][1] > 2 * TIMEOUT_S - 0.3, f"the second read ended after {second[0][1]:.2f} s"


def test_the_status_comes_once_the_tsd_is_read(server, http_mock, tsd_path):
    instance = server(fetch_timeout_s=TIMEOUT_S)
    mark = stalled(instance, http_mock, tsd_path, "ahead")
    behind = instance.send(setup_command(tsd_path.as_uri(), "behind", 3600))
    time.sleep(TIMEOUT_S / 2)
    assert statuses(instance, mark, "behind") == [], statuses(instance, mark, "behind")

    instance.wait_for_setup(behind, "behind", timeout=10.0)
    assert instance.wait_for_log("test scheduled: behind")
    assert errors(instance, behind, "behind") == [], errors(instance, behind, "behind")


def test_a_setup_cancelled_while_its_tsd_is_read_is_dropped(server, http_mock, tsd_path):
    """the read runs to its end, its error is not published"""
    instance = server(fetch_timeout_s=TIMEOUT_S)
    mark = stalled(instance, http_mock, tsd_path, "dropped")
    instance.expect_no_error(instance.cancel("dropped"))

    instance.wait_for_setup(mark, "dropped", timeout=10.0)
    assert statuses(instance, mark, "dropped") == ["TEST_FAILED"], statuses(instance, mark, "dropped")
    assert errors(instance, mark, "dropped") == [], errors(instance, mark, "dropped")
    assert instance.wait_for_log("test cancelled: dropped")


def test_a_setup_cancelled_while_it_waits_for_its_turn_is_dropped(server, http_mock, tsd_path):
    instance = server(fetch_timeout_s=TIMEOUT_S)
    stalled(instance, http_mock, tsd_path, "ahead")
    mark = instance.send(setup_command(tsd_path.as_uri(), "waiting", 3600))
    instance.expect_no_error(instance.cancel("waiting"))

    instance.wait_for_setup(mark, "waiting", timeout=10.0)
    assert statuses(instance, mark, "waiting") == ["TEST_FAILED"], statuses(instance, mark, "waiting")
    assert "test scheduled: waiting" not in instance.log, instance.log


def test_a_test_id_that_is_being_read_is_refused(server, http_mock, tsd_path):
    instance = server(fetch_timeout_s=TIMEOUT_S)
    mark = stalled(instance, http_mock, tsd_path, "twice")
    again = instance.send(setup_command(tsd_path.as_uri(), "twice", 7200))
    message, seconds = instance.expect_error(again)
    assert "test id already scheduled" in message, message
    assert seconds < 1.0, f"the refusal took {seconds:.2f} s"

    # the refusal names the same test, so the first setup is waited for by its status
    assert wait_for_status(instance, mark, "twice") == ["TEST_FAILED"], statuses(instance, mark, "twice")


def test_a_start_time_that_passes_while_the_tsd_is_read_is_refused(server, http_mock, tsd_path):
    """the setup waits behind a stalled one past its own start time. the start time is in
    whole seconds, two seconds ahead is one to two seconds from now"""
    instance = server(fetch_timeout_s=3.0)
    stalled(instance, http_mock, tsd_path, "ahead")
    mark = instance.send(setup_command(tsd_path.as_uri(), "late", 2))
    instance.wait_for_setup(mark, "late", timeout=10.0)

    found = errors(instance, mark, "late")
    assert len(found) == 1 and "starting time is in the past" in found[0][0], found
    assert wait_for_status(instance, mark, "late") == ["TEST_FAILED"], statuses(instance, mark, "late")


def test_a_step_read_over_http_by_name(server, http_mock, rid_path, tmp_path):
    """the rid of a step is looked up by name as well as the tsd. the timeout covers a
    refusal from ::1 first, see test_fetch"""
    instance = server(fetch_timeout_s=6.0)
    mock = http_mock(directory=rid_path.parent, mode="serve")
    url = mock.url("rid.json").replace("127.0.0.1", "localhost")
    tsd = write_tsd(tmp_path / "named-tsd.json", [(0.5, url)])
    mark = instance.setup(tsd.as_uri(), test_id="named")
    assert errors(instance, mark, "named") == [], errors(instance, mark, "named")
    assert instance.wait_for_log("test scheduled: named")
