#pragma once
#include <memory>
#include <cstdint>
#include <vector>
#include <string>
#include <functional>
#include <variant>
#include "SCG/Utility/Tls.hpp"

namespace Sagax::SCG {

    struct MqttClient {
        struct Impl;
        std::unique_ptr<Impl> impl;

        struct Message {
            std::string topic;
            std::vector<std::uint8_t> bytes;
            std::uint8_t qos = 2;
            bool retain = false;
        };

        using UpdateCallback = std::function<void()>;

        struct Configuration {
            std::string host;
            std::int32_t port;
            // tls 1.3 with the host name checked against the certificate of the broker. it
            // needs the ca file, the cert and the key are sent when given
            bool tls;
            TlsFiles tlsFiles;
            std::int32_t keepAlive_s;
            std::vector<std::string> subscribeTopics;
            // the broker sends a message at the lower of this and the qos it was published at
            std::uint8_t subscribeQos;
            std::string clientId;
            bool logMessages = false;
            std::vector<std::int32_t> reconnectDelays_ms;
            std::int32_t maxQueueSize;
            UpdateCallback onUpdate;
        };

        static void LibraryInit();
        static void LibraryCleanup();

        MqttClient();
        ~MqttClient();

        void Configure(Configuration config);
        void Start();
        void Stop();
        bool IsRunning();
        void Push(Message message);
        bool Pop(Message &message);
    };

}


