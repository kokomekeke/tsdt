#pragma once
#include <optional>
#include <string>

namespace Sagax::SCG {

    // pem files of a tls connection, shared by the mqtt client and the https fetch
    // the ca file holds the certificates the server is checked against. the cert and the key
    // are the certificate of this machine, sent to a server that asks for one. they are given
    // together or not at all
    struct TlsFiles {
        std::optional<std::string> caFile;
        std::optional<std::string> certFile;
        std::optional<std::string> keyFile;
    };

}
