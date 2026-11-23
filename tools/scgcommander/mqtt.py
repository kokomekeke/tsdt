"""The broker connection, a thin layer over paho-mqtt.

paho runs the connection on a thread of its own and reconnects by itself. Every callback
given here is called on that thread
"""

import paho.mqtt.client as paho

from messages import COMMAND_QOS

CLIENT_ID = "Commander"
SUBSCRIBE_QOS = 2
KEEP_ALIVE_S = 60
RECONNECT_MIN_S = 1
RECONNECT_MAX_S = 5


class MqttConnection:
    def __init__(self, config, on_message, on_state, on_publish):
        """on_message(topic, payload_bytes, qos, retain), on_state(connected, text),
        on_publish(topic, payload_text, qos)
        """
        self.config = config
        self.on_message = on_message
        self.on_state = on_state
        self.on_publish = on_publish

        topics = []
        for t in (config.signal_log_topic, config.test_log_topic, config.error_log_topic):
            if t not in topics:
                topics.append(t)
        self.topics = topics

        c = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=CLIENT_ID)
        if config.broker_tls:
            c.tls_set(
                ca_certs=config.tls_ca_file,
                certfile=config.tls_cert_file,
                keyfile=config.tls_key_file,
            )
        c.reconnect_delay_set(RECONNECT_MIN_S, RECONNECT_MAX_S)
        c.on_connect = self._connected
        c.on_disconnect = self._disconnected
        c.on_message = self._message
        self.client = c

    def start(self):
        self.on_state(False, f"connecting to {self.config.broker_host}:{self.config.broker_port}")
        self.client.connect_async(self.config.broker_host, self.config.broker_port, KEEP_ALIVE_S)
        self.client.loop_start()

    def stop(self):
        """The callbacks are dropped first. the caller may be the thread they would wait for"""
        self.client.on_connect = None
        self.client.on_disconnect = None
        self.client.on_message = None
        self.client.disconnect()
        self.client.loop_stop()

    def publish(self, payload):
        """Returns False when the client is not connected. paho would queue the message
        then, and send it on a reconnect that may come much later
        """
        if not self.client.is_connected():
            return False
        topic = self.config.command_topic
        self.client.publish(topic, payload, qos=COMMAND_QOS, retain=False)
        self.on_publish(topic, payload, COMMAND_QOS)
        return True

    def _connected(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self.on_state(False, f"refused by the broker: {reason_code}")
            return
        for t in self.topics:
            client.subscribe(t, qos=SUBSCRIBE_QOS)
        self.on_state(True, f"connected to {self.config.broker_host}:{self.config.broker_port}")

    def _disconnected(self, client, userdata, flags, reason_code, properties):
        self.on_state(False, f"disconnected: {reason_code}, reconnecting")

    def _message(self, client, userdata, msg):
        self.on_message(msg.topic, msg.payload, msg.qos, msg.retain)
