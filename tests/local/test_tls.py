"""tls on the two connections the server makes: to the broker and to an https location.

The certificates are the ones under data/tls. The broker and the https servers here want
tls 1.3 and a client certificate signed by the test authority, so a test that gets through
has checked the server and been checked by it in one go. Each refusal test changes one
thing: the certificate of the server, the name it is reached by, or the one of the client.
"""

import json
import time

import pytest

from helpers.binaries import ROOT
from helpers.mqttbroker import Broker
from helpers.server import ScgServer, cancel_command
from helpers.tls import server_context, set_tls_files

CONFIG = ROOT / "tests" / "local" / "data" / "config.json"


def write_config(tmp_path, name, change):
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    change(config)
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(config, indent=4), encoding="utf-8")
    return path


def lint(build, args):
    result = build.run("scglint", args)
    return result.returncode, result.stdout + result.stderr


def tls_broker_config(config, **files):
    config["mqtt"]["broker_tls"] = True
    set_tls_files(config, **files)


@pytest.fixture
def tls_broker():
    """A broker of its own for each test, so a client refused here is not left connected elsewhere."""
    made = []

    def make(cert="server", require_client_cert=True):
        broker = Broker(tls=server_context(cert, require_client_cert)).start()
        made.append(broker)
        return broker

    yield make
    for broker in made:
        broker.stop()


@pytest.fixture
def launched(build, tmp_path):
    """scgserver processes that are only launched, for connections that have to fail."""
    made = []

    def make(broker, config_changes):
        instance = ScgServer(build, broker, tmp_path, config_changes=config_changes)
        made.append(instance)
        return instance.launch()

    yield make
    for instance in made:
        instance.stop()


# the broker


def test_the_server_talks_to_a_tls_broker(server, tls_broker):
    broker = tls_broker()
    instance = server(on_broker=broker, config_changes=tls_broker_config)
    mark = instance.send(cancel_command("nosuchtest"))
    message, _ = instance.expect_error(mark)
    assert 'unknown test id: "nosuchtest"' in message, message


# name, broker certificate, files of the client, a text the server log has to carry
REFUSED_BROKERS = [
    ("untrusted_broker", "other-server", {}, "certificate verify failed"),
    ("broker_of_another_name", "server-wrong-name", {}, "certificate verify failed"),
    ("no_client_cert", "server", dict(cert=None, key=None), "certificate required"),
    ("untrusted_client_cert", "server", dict(cert="other-client.crt", key="other-client.key"), "unknown ca"),
]


@pytest.mark.parametrize("name,cert,files,expected", REFUSED_BROKERS, ids=[c[0] for c in REFUSED_BROKERS])
def test_a_tls_broker_connection_is_refused(launched, tls_broker, name, cert, files, expected):
    broker = tls_broker(cert)
    instance = launched(broker, lambda config: tls_broker_config(config, **files))
    assert instance.wait_for_log(expected, timeout=10.0), instance.log
    time.sleep(0.5)
    assert not broker.is_subscribed(instance.command_topic), instance.log


def test_a_tls_broker_without_a_ca_file_is_refused_at_startup(build, tmp_path):
    path = write_config(tmp_path, "noca", lambda config: tls_broker_config(config, ca=None))
    result = build.run("scgserver", [path], cwd=tmp_path)
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "mqtt.broker_tls needs tls_ca_file" in output, output


# https, through scglint. it reads the same way the server does, and the server is checked
# once at the end


@pytest.fixture
def https_mock(http_mock, tsd_path):
    def make(cert="server", require_client_cert=True, **options):
        return http_mock(directory=tsd_path.parent, tls=server_context(cert, require_client_cert), **options)
    return make


@pytest.fixture
def tls_config(tmp_path):
    def make(fetch_timeout_s=2.0, **files):
        def change(config):
            set_tls_files(config, **files)
            config["scenario_fetch_timeout_s"] = fetch_timeout_s
        return write_config(tmp_path, f"tls-{fetch_timeout_s}", change)
    return make


def test_an_https_location_is_read(build, https_mock, tls_config):
    mock = https_mock()
    code, output = lint(build, ["tsd", tls_config(), mock.url("tsd.json")])
    assert code == 0, output


def test_an_https_location_is_read_by_name(build, https_mock, tls_config):
    """the name goes out by sni and is checked against the dns name of the certificate.
    localhost can give ::1 first, which the mock does not listen on, see test_fetch.py"""
    mock = https_mock()
    code, output = lint(build, ["tsd", tls_config(6.0), mock.url("tsd.json", host="localhost")])
    assert code == 0, output


def test_a_plain_location_is_still_read_next_to_tls_files(build, http_mock, tsd_path, tls_config):
    mock = http_mock(directory=tsd_path.parent)
    code, output = lint(build, ["tsd", tls_config(), mock.url("tsd.json")])
    assert code == 0, output


# name, server certificate, the host of the location, files of the client, the text
REFUSED_LOCATIONS = [
    ("no_ca_file", "server", "127.0.0.1", dict(ca=None), "an https location needs a ca file"),
    ("untrusted_server", "other-server", "127.0.0.1", {}, "was refused: unable to get local issuer certificate"),
    ("address_not_in_cert", "server-wrong-name", "127.0.0.1", {}, "was refused: IP address mismatch"),
    ("no_client_cert", "server", "127.0.0.1", dict(cert=None, key=None), "certificate required"),
    ("untrusted_client_cert", "server", "127.0.0.1", dict(cert="other-client.crt", key="other-client.key"), "unknown ca"),
]


@pytest.mark.parametrize(
    "name,cert,host,files,expected", REFUSED_LOCATIONS, ids=[c[0] for c in REFUSED_LOCATIONS]
)
def test_an_https_location_is_refused(build, https_mock, tls_config, name, cert, host, files, expected):
    mock = https_mock(cert)
    code, output = lint(build, ["tsd", tls_config(**files), mock.url("tsd.json", host=host)])
    assert code == 2, output
    assert expected in output, output


def test_a_name_not_in_the_certificate_is_refused(build, https_mock, tls_config):
    mock = https_mock("server-wrong-name")
    code, output = lint(build, ["tsd", tls_config(6.0), mock.url("tsd.json", host="localhost")])
    assert code == 2, output
    assert "was refused: hostname mismatch" in output, output


def test_a_handshake_can_run_out_of_time(build, http_mock, tsd_path, tls_config):
    """a plain server that never answers the hello"""
    mock = http_mock(directory=tsd_path.parent, mode="stall", seconds=30.0)
    code, output = lint(build, ["tsd", tls_config(0.5), mock.url("tsd.json", scheme="https")])
    assert code == 2, output
    assert "timed out in the tls handshake" in output, output


def test_the_server_reads_an_https_location(server, https_mock):
    instance = server(config_changes=set_tls_files)
    mock = https_mock()
    mark = instance.setup(mock.url("tsd.json"), test_id="overtls")
    instance.expect_no_error(mark)
    assert instance.wait_for_log("test scheduled: overtls")


# the files, checked by scglint config and at startup


# name, files, the text
BAD_FILES = [
    ("missing_file", dict(ca="nope.crt"), "tls file not found"),
    ("ca_not_pem", dict(ca="client.key"), "failed to load the ca file"),
    ("key_of_another_cert", dict(key="server.key"), "failed to load the key file"),
    ("cert_without_key", dict(key=None), "tls_cert_file and tls_key_file are given together or not at all"),
    ("key_without_cert", dict(cert=None), "tls_cert_file and tls_key_file are given together or not at all"),
]


def test_a_config_with_tls_files_is_accepted(build, tls_config):
    code, output = lint(build, ["config", tls_config()])
    assert code == 0, output


@pytest.mark.parametrize("name,files,expected", BAD_FILES, ids=[c[0] for c in BAD_FILES])
def test_bad_tls_files_are_refused(build, tls_config, name, files, expected):
    code, output = lint(build, ["config", tls_config(**files)])
    assert code == 1, output
    assert expected in output, output


def test_a_tls_broker_without_a_ca_file_is_refused_by_lint(build, tmp_path):
    path = write_config(tmp_path, "noca", lambda config: tls_broker_config(config, ca=None))
    code, output = lint(build, ["config", path])
    assert code == 1, output
    assert "mqtt.broker_tls needs tls_ca_file" in output, output
