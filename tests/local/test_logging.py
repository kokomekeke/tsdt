"""The line the mqtt client writes for every message that crosses the connection.

Both programs turn it on, so the log of a server holds one line per message in each
direction, with the topic, the quality of service, the retain flag, the size and the
payload. The lines are at trace level, which only the log file under logs/ takes, the
console stops at debug. The size is always there; a payload over 256 bytes is replaced with [hidden] so
that one line stays readable when a whole rid error goes out.

Nothing else logs a payload any more. The server says what a command turned out to be
and leaves the bytes to these lines.
"""

import json
import re

from helpers.server import utc_string

LINE = r"mqtt {} \[[^\]]+\] qos \d+ retain \d+ \({} bytes\): {}"
HIDDEN = re.compile(LINE.format("in", r"\d+", r"\[hidden\]"))
SHOWN = re.compile(LINE.format("in", r"\d+", r"\{"))


def test_an_incoming_message_is_logged(scgserver):
    mark = scgserver.int_stop()
    scgserver.expect_error(mark)
    assert "mqtt in [" in scgserver.file_log, scgserver.file_log


def test_an_outgoing_message_is_logged(scgserver):
    mark = scgserver.int_stop()
    # the client logs a message after it handed it on, the barrier waits for that line
    assert len(scgserver.barrier(mark)) == 1
    assert "mqtt out [" in scgserver.file_log, scgserver.file_log


def test_the_size_is_in_the_line_of_a_payload_that_is_shown(scgserver):
    mark = scgserver.int_stop()
    scgserver.expect_error(mark)
    assert SHOWN.search(scgserver.file_log), scgserver.file_log


def test_a_short_payload_is_logged_whole(scgserver):
    """the json the test suite writes keeps a space after each colon"""
    mark = scgserver.int_stop()
    scgserver.expect_error(mark)
    assert '"command": "INT_STOP"' in scgserver.file_log, scgserver.file_log


def test_a_long_payload_is_hidden(scgserver, tsd_path):
    """padded with vehicle, which the IRD allows and this server does not read"""
    filler = "v" * 300
    payload = json.dumps({
        "command": "TEST_SETUP",
        "extras": {
            "scenario_url": tsd_path.as_uri(),
            "start_time": utc_string(3600),
            "test_id": "padded",
            "vehicle": filler,
        },
    })
    assert len(payload) > 256, len(payload)

    mark = scgserver.send(payload)
    scgserver.expect_no_error(mark)
    assert scgserver.wait_for_log("test scheduled: padded")
    assert HIDDEN.search(scgserver.file_log), scgserver.file_log
    assert filler not in scgserver.file_log, scgserver.file_log


def test_the_topic_and_the_quality_of_service_are_in_the_line(scgserver):
    """the server publishes a session log at qos 1 and reads the command topic at the qos it was sent"""
    mark = scgserver.int_stop()
    assert len(scgserver.barrier(mark)) == 1
    assert re.search(
        r"mqtt out \[" + re.escape(scgserver.error_log_topic) + r"\] qos 1 retain 0 \(\d+ bytes\): ",
        scgserver.file_log,
    ), scgserver.file_log


def test_log_mqtt_false_turns_the_lines_off(server):
    def changes(config):
        config["log_mqtt"] = False
    instance = server(config_changes=changes)
    mark = instance.int_stop()
    assert len(instance.barrier(mark)) == 1
    assert "mqtt in [" not in instance.file_log, instance.file_log
    assert "mqtt out [" not in instance.file_log, instance.file_log


def test_the_command_is_logged_by_name_without_its_payload(scgserver, tsd_path):
    """what replaced the per command lines that used to print the fields"""
    mark = scgserver.setup(tsd_path.as_uri(), test_id="named", seconds_ahead=3600)
    scgserver.expect_no_error(mark)
    assert scgserver.wait_for_log("as TEST_SETUP"), scgserver.log
    assert "scenario_url=" not in scgserver.log, scgserver.log
