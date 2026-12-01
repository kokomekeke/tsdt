# SERVER CONFIG

One json file, given to `scgserver` as its only argument, and to `scglint config`,
`scglint rid` and `scglint tsd` as their first. The ones that ship with the repository
are under `assets/config`.

The parser allows `//` comments and a trailing comma, so a plain json library will refuse
these files.

| key | required | what it is |
|---|---|---|
| `recording_directory` | yes | where a prepared test writes its recordings |
| `mock_radios` | yes | every radio is replaced by a device that only paces the pipeline |
| `status_update_period_s` | yes | how often the signal status is published while nothing changes |
| `start_ahead_s` | yes | how early the pipeline starts, its output held back until the exact time |
| `scenario_fetch_timeout_s` | no, 2.0 | the whole exchange with the machine a tsd or rid is read from, the lookup of its name not included |
| `mock_gnss` | no, false | a gnss spoofer is replaced by silence instead of being generated |
| `log_mqtt` | no, true | the mqtt client logs a line for every message it sends and receives |
| `tls_ca_file` | no | pem file of the certificates a server is checked against, see tls below |
| `tls_cert_file` | no | pem file of the certificate this machine sends to a server, given together with `tls_key_file` |
| `tls_key_file` | no | pem file of the private key of `tls_cert_file` |
| `radios` | yes | the radios this machine has, see below |
| `mqtt` | yes | broker and topics, see below |
| `gnss` | no | the gnss spoofers, see below. Left out, every key in it takes its default |

A relative `recording_directory`, `gnss.ephemeris_file` or tls file is taken from the
directory the server runs in, not from the one the config is in.

## radios

Each entry has an `id`, a `type` and a `parameters` object. The id is what a rid names, so
a rid only makes sense next to the config that gives the radios their ids.

| type | parameters |
|---|---|
| `UsrpB200` | `serial` |
| `Sidekiq` | `serial`, and `handlers`, one transmit port per channel, named `A1`, `A2`, `B1`, `B2` |

## mqtt

| key | what it is |
|---|---|
| `broker_host` | the machine mosquitto runs on |
| `broker_port` | usually 1883, and 8883 with tls |
| `broker_tls` | the connection to the broker is tls, see below |
| `command_topic` | commands are read here |
| `test_log_topic` | test status messages are published here |
| `signal_log_topic` | signal status messages are published here |
| `error_log_topic` | error messages are published here |

Nothing stops two of these topics from being the same string, and the test suite points
the signal and error topics at one topic on purpose.

## gnss

| key | required | what it is |
|---|---|---|
| `ephemeris_file` | no, empty | rinex navigation file, needed by any rid with a gnss spoofer. Its ephemerides are moved to the time of the test |
| `prerecord` | no, true | a gnss spoofer is recorded while the test is prepared. When false the engine generates it while the test plays, with one thread |
| `prepare_rate` | no, 1.0 | seconds of preparation estimated for each second of a recorded gnss spoofer. A test is refused when the preparations would not finish before its start |
| `noise` | no, false | white noise over the whole sample rate is added to a gnss spoofer, recorded or not. A mocked spoofer stays silent |
| `noise_dBFSHz` | no, -70.0 | the density of that noise in dBFS/Hz, see below |

A sample of magnitude 1 is full scale, 0 dBFS, the largest value the radio's converter
takes. dBFS/Hz is the noise power in one hz relative to that, so white noise of `d` dBFS/Hz
over the sample rate `fs` has the power `d + 10*log10(fs)` dBFS, split evenly over the real
and the imaginary part. -70 dBFS/Hz is the noise the gnss engine added on its own at
20 MHz: a standard deviation of 1 in each part, 3 dBFS in all.

## tls

The broker connection uses tls when `broker_tls` is true, and a tsd or a rid is read over
tls when its location begins with `https://`. Plain `http://` and `broker_tls: false` keep
working next to it. Both use the same three files:

- `tls_ca_file` holds the certificates of the authorities that signed the certificates of
  the broker and of the http server. It is required when either uses tls.
- `tls_cert_file` and `tls_key_file` are the certificate of this machine and its private
  key. They are sent when a server asks for a certificate. The key is a secret, it stays
  on the machine and never goes into this repository.

The connection is tls 1.3. The certificate of the server has to list the name or the
address the config or the location gives for it, so a broker reached as `10.1.1.81` needs
that address in its certificate.

`scglint config` and the server at startup load the files and refuse a missing file, a
file that is not pem and a key that does not belong to the certificate. A missing
`tls_ca_file` for an `https://` location only shows when the location is read.

On the sisi machine, `sisi-rsg`, the files are in `/home/sagax/sgx/sisi-tls/`:

~~~json
"tls_ca_file": "/home/sagax/sgx/sisi-tls/ca.crt",
"tls_cert_file": "/home/sagax/sgx/sisi-tls/sisi-rsg.crt",
"tls_key_file": "/home/sagax/sgx/sisi-tls/sisi-rsg.key",
~~~

The certificate of the machine is made from a request written on the machine itself, so
the key never leaves it. The owner of the authority signs the request and sends back the
certificate:

~~~bash
cd /home/sagax/sgx/sisi-tls
openssl req -newkey rsa:2048 -nodes -keyout sisi-rsg.key -out sisi-rsg.csr -subj "/CN=sisi-rsg"
chmod 600 sisi-rsg.key
# sisi-rsg.csr goes to the owner of the authority, sisi-rsg.crt and ca.crt come back
~~~

~~~json
{
    "recording_directory": "recordings",
    "mock_radios": true,
    "status_update_period_s": 60.0,
    "start_ahead_s": 2.0,
    "scenario_fetch_timeout_s": 2.0,
    "radios": [
        {
            "id": "r0",
            "type": "Sidekiq",
            "parameters": {
                "serial": "TEST0",
                "handlers": [ "A1", "B1" ]
            }
        }
    ],
    "mqtt": {
        "broker_host": "127.0.0.1",
        "broker_port": 1883,
        "broker_tls": false,
        "command_topic": "cmd/test",
        "signal_log_topic": "tm/test",
        "test_log_topic": "tm/test/test",
        "error_log_topic": "tm/test"
    }
}
~~~

`scglint config <path>` checks one of these on its own.
