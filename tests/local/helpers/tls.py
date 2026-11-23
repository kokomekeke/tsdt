"""The test certificates under data/tls and the tls side of the servers the tests run.

Every certificate there is signed by ca.crt, except other-server and other-client, which
are signed by an authority the tests never trust. See data/README.md.
"""

import ssl

from .binaries import ROOT

TLS_DATA = ROOT / "tests" / "local" / "data" / "tls"


def tls_path(name):
    return (TLS_DATA / name).as_posix()


def server_context(cert="server", require_client_cert=True):
    """tls 1.3 only, so a client that would fall back to an older version fails."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(tls_path(f"{cert}.crt"), tls_path(f"{cert}.key"))
    if require_client_cert:
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(tls_path("ca.crt"))
    return ctx


def set_tls_files(config, ca="ca.crt", cert="client.crt", key="client.key"):
    """Names the files in a config dict. None leaves the key out."""
    for name, value in (("tls_ca_file", ca), ("tls_cert_file", cert), ("tls_key_file", key)):
        config.pop(name, None)
        if value is not None:
            config[name] = tls_path(value)
