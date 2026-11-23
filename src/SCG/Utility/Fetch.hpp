#pragma once
#include <cstddef>
#include <string>
#include "Tls.hpp"

namespace Sagax::SCG {

    // reads the bytes at a location into out. returns the reason of a failure, empty on success
    // out is only written on success
    // "file:///C:/dir/name.json" on windows and "file:///dir/name.json" elsewhere, the percent
    // escapes are decoded
    // "http://host[:port]/target" and "https://host[:port]/target", the target includes the
    // query. the host is an ip address or a name, a name is looked up on the calling thread
    // https is tls 1.3. the certificate of the server has to check out against tls.caFile and
    // name the host of the location. tls.certFile and tls.keyFile are sent when given. an https
    // location without tls.caFile is an error, the other locations do not read tls
    // any other location is an error
    // the timeout covers the connect, the tls handshake, the request and the response together.
    // the lookup and a file are not timed, a lookup ends when the system gives up
    // a status other than 200 is an error
    // a body over bodyLimit is an error and nothing is read past it. a file has no limit
    // it can be called from several threads at once and does not throw
    std::string Fetch(
        const std::string &location,
        double timeout_s,
        const TlsFiles &tls,
        std::string &out,
        std::size_t bodyLimit = 64 * 1024 * 1024
    );

    // loads the files that are given the way an https fetch does. returns the reason of a
    // failure, empty on success. a key that does not belong to the cert is a failure
    std::string CheckTlsFiles(const TlsFiles &tls);

}
