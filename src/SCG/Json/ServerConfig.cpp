#include "Json/JsonParser.hpp"
#include "ServerConfig.hpp"

using namespace Sagax::Json;

namespace Sagax::SCG {
    namespace {

        struct RadioParser : public JsonObjectParser<ServerConfig::Radio> {
            struct RadioVariantParser : public JsonVariantParser<ServerConfig::Radio::Variant> {
                struct UsrpB200Parser : public JsonObjectParser<ServerConfig::Radio::UsrpB200> {
                    UsrpB200Parser() {
                        AddParam(&ServerConfig::Radio::UsrpB200::serial, JsonPrimitiveParser<std::string>{}, "serial");
                    }
                };
                struct SidekiqParser : public JsonObjectParser<ServerConfig::Radio::Sidekiq> {
                    SidekiqParser() {
                        AddParam(&ServerConfig::Radio::Sidekiq::serial, JsonPrimitiveParser<std::string>{}, "serial");
                        auto arrH = AddParam(&ServerConfig::Radio::Sidekiq::handlers, JsonArrayParser<std::string>{}, "handlers");
                        arrH->SetItemParser(JsonPrimitiveParser<std::string>{});
                    }
                };

                RadioVariantParser() {
                    this->typeTagKey = "type";
                    AddAlt<ServerConfig::Radio::UsrpB200>("UsrpB200", "parameters", UsrpB200Parser{});
                    AddAlt<ServerConfig::Radio::Sidekiq>("Sidekiq", "parameters", SidekiqParser{});
                }
            };

            RadioParser() {
                AddParam(&ServerConfig::Radio::id, JsonPrimitiveParser<std::string>{}, "id");
                AddParamFlat(&ServerConfig::Radio::variant, RadioVariantParser{});
            }
        };

        struct MqttParser : public JsonObjectParser<ServerConfig::Mqtt> {
            MqttParser() {
                AddParam(&ServerConfig::Mqtt::brokerHost, JsonPrimitiveParser<std::string>{}, "broker_host");
                AddParam(&ServerConfig::Mqtt::brokerPort, JsonPrimitiveParser<std::int32_t>{}, "broker_port");
                AddParam(&ServerConfig::Mqtt::brokerTls, JsonPrimitiveParser<bool>{}, "broker_tls");
                AddParam(&ServerConfig::Mqtt::commandTopic, JsonPrimitiveParser<std::string>{}, "command_topic");
                AddParam(&ServerConfig::Mqtt::signalLogTopic, JsonPrimitiveParser<std::string>{}, "signal_log_topic");
                AddParam(&ServerConfig::Mqtt::testLogTopic, JsonPrimitiveParser<std::string>{}, "test_log_topic");
                AddParam(&ServerConfig::Mqtt::errorLogTopic, JsonPrimitiveParser<std::string>{}, "error_log_topic");
            }
        };

        struct GnssParser : public JsonObjectParser<ServerConfig::Gnss> {
            GnssParser() {
                AddParamDef(&ServerConfig::Gnss::ephemerisFile, JsonPrimitiveParser<std::string>{}, std::string(""), "ephemeris_file");
                AddParamDef(&ServerConfig::Gnss::prerecord, JsonPrimitiveParser<bool>{}, true, "prerecord");
                AddParamDef(&ServerConfig::Gnss::prepareRate, JsonPrimitiveParser<double>{}, 1.0, "prepare_rate");
                AddParamDef(&ServerConfig::Gnss::noise, JsonPrimitiveParser<bool>{}, false, "noise");
                AddParamDef(&ServerConfig::Gnss::noise_dBFSHz, JsonPrimitiveParser<double>{}, -70.0, "noise_dBFSHz");
            }
        };

        // the keys sit in the config object itself, next to the ones of ServerConfig
        struct TlsFilesParser : public JsonObjectParser<TlsFiles> {
            TlsFilesParser() {
                AddParamOpt(&TlsFiles::caFile, JsonPrimitiveParser<std::string>{}, "tls_ca_file");
                AddParamOpt(&TlsFiles::certFile, JsonPrimitiveParser<std::string>{}, "tls_cert_file");
                AddParamOpt(&TlsFiles::keyFile, JsonPrimitiveParser<std::string>{}, "tls_key_file");
            }
        };

        struct ServerConfigParser : JsonObjectParser<ServerConfig> {
            ServerConfigParser() {
                AddParam(&ServerConfig::recordingDir, JsonPrimitiveParser<std::string>{}, "recording_directory");
                AddParam(&ServerConfig::mockRadios, JsonPrimitiveParser<bool>{}, "mock_radios");
                AddParamDef(&ServerConfig::mockGnss, JsonPrimitiveParser<bool>{}, false, "mock_gnss");
                AddParamDef(&ServerConfig::logMqtt, JsonPrimitiveParser<bool>{}, true, "log_mqtt");
                AddParam(&ServerConfig::statusUpdatePeriod_s, JsonPrimitiveParser<double>{}, "status_update_period_s");
                AddParam(&ServerConfig::startAhead_s, JsonPrimitiveParser<double>{}, "start_ahead_s");
                AddParamDef(&ServerConfig::scenarioFetchTimeout_s, JsonPrimitiveParser<double>{}, 2.0, "scenario_fetch_timeout_s");
                auto p0 = AddParam(&ServerConfig::radios, JsonArrayParser<ServerConfig::Radio>{}, "radios");
                AddParam(&ServerConfig::mqtt, MqttParser{}, "mqtt");
                AddParamDef(&ServerConfig::gnss, GnssParser{}, ServerConfig::Gnss{ "", true, 1.0, false, -70.0 }, "gnss");
                AddParamFlat(&ServerConfig::tls, TlsFilesParser{});

                p0->SetItemParser(RadioParser{});
            }
        };

        ServerConfigParser serverConfigParser;
    }

    bool ParseServerConfig(const std::string &s, ServerConfig &out, Json::JsonIssues &e) {
        return Json::ParseDocument<ServerConfig>(serverConfigParser, s, out, e);
    }

    std::optional<std::string> SerializeServerConfig(const ServerConfig &t, Json::JsonIssues &e) {
        return Json::SerializeDocument<ServerConfig>(serverConfigParser, t, true, e);
    }



}



