"""The part of the scgserver config the commander needs: the broker, the topics and the tls
files. The rest of the config is not read, the server checks it.
"""

import json
from dataclasses import dataclass


@dataclass
class Config:
    broker_host: str
    broker_port: int
    broker_tls: bool
    command_topic: str
    signal_log_topic: str
    test_log_topic: str
    error_log_topic: str
    status_update_period_s: float
    tls_ca_file: str | None
    tls_cert_file: str | None
    tls_key_file: str | None


class ConfigError(Exception):
    pass


def load_config(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError as e:
        raise ConfigError(f"could not open {path}: {e}") from e
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path} is not json: {e}") from e

    def need(obj, key, kind, where):
        if key not in obj:
            raise ConfigError(f"missing {where}{key}")
        value = obj[key]
        # bool is an int in python, a port of true is refused here
        if not isinstance(value, kind) or (kind is not bool and isinstance(value, bool)):
            raise ConfigError(f"{where}{key} has the wrong type")
        return value

    if not isinstance(doc, dict):
        raise ConfigError("the config is not a json object")
    mqtt = need(doc, "mqtt", dict, "")

    cert = doc.get("tls_cert_file")
    key = doc.get("tls_key_file")
    if (cert is None) != (key is None):
        raise ConfigError("tls_cert_file and tls_key_file are given together or not at all")

    return Config(
        broker_host=need(mqtt, "broker_host", str, "mqtt."),
        broker_port=need(mqtt, "broker_port", int, "mqtt."),
        broker_tls=need(mqtt, "broker_tls", bool, "mqtt."),
        command_topic=need(mqtt, "command_topic", str, "mqtt."),
        signal_log_topic=need(mqtt, "signal_log_topic", str, "mqtt."),
        test_log_topic=need(mqtt, "test_log_topic", str, "mqtt."),
        error_log_topic=need(mqtt, "error_log_topic", str, "mqtt."),
        status_update_period_s=float(need(doc, "status_update_period_s", (int, float), "")),
        tls_ca_file=doc.get("tls_ca_file"),
        tls_cert_file=cert,
        tls_key_file=key,
    )
