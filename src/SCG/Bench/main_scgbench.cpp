// times the signal generation of the scenario pipeline, the way scgserver runs it with
// prerecord_gnss=false
//
//     scgbench <ephemerisFile>
//
// a case is one output of one channel with nSignals events of the same kind, each over the
// whole length, so they run in parallel and are summed. the output takes the samples and
// drops them, nothing is written. every run builds the pipeline, Setup, Init, Start, Join and
// Dispose. init is the time of Init, where the gnss engines open. run is from Start to the
// return of Join. the start time is set to the moment of Start, so the sink never waits for
// it. realtime is the length of the signal over the median run
//
// writes output/generator-bench/<local time>/ under the current directory:
// - log.txt: everything that is logged
// - report.txt: the table, the same as the last message of the log
//
// the gnss signals are L1CA, E1, B1C and B1I. the output is centered between B1I and the
// others, so every one of them is within the band

#include <algorithm>
#include <chrono>
#include <cmath>
#include <ctime>
#include <exception>
#include <filesystem>
#include <format>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <memory>
#include <span>
#include <string>
#include <vector>

#include "Common/Assert.hpp"
#include "Common/Defer.hpp"
#include "Common/Logger.hpp"
#include "Common/ThreadPool.hpp"

#include "SCG/Output/OutputDevice.hpp"
#include "SCG/Scenario/PipelineConfig.hpp"
#include "SCG/Scenario/ScenarioPipeline.hpp"
#include "SCG/Signal/Gnss.hpp"
#include "SCG/Signal/SignalTransform.hpp"

namespace {

    using namespace Sagax;
    using namespace Sagax::SCG;
    using Clock = std::chrono::steady_clock;
    using GnssSignal = SignalVariant::GnssSpoofing::Signal;

    const double sampleRate = 20e6;
    const double duration_s = 30.0;
    const std::int32_t nRepeats = 3;
    const std::vector<std::int32_t> signalCounts = { 1, 2, 4 };
    const std::vector<GnssSignal> gnssSignals = { GnssSignal::gpsL1ca, GnssSignal::galE1, GnssSignal::bdsB1c, GnssSignal::bdsB1i };

    enum class Kind { cw, noise, gnss };

    // counts the samples it takes and drops them
    struct DiscardOutputDevice : public OutputDevice {
        std::int64_t nSamples = 0;

        void Start() override {
        }
        void Stop() override {
        }
        void Take(const std::vector<std::span<const SCGSample>> &channels, [[maybe_unused]] std::optional<std::chrono::system_clock::time_point> time) override {
            nSamples += std::int64_t(channels[0].size());
        }
        void Flush() override {
        }
    };

    struct RunResult {
        double init_ms;
        double run_ms;
    };

    std::string KindName(Kind kind) {
        switch(kind) {
            case Kind::cw: return "cw";
            case Kind::noise: return "noise";
            case Kind::gnss: return "gnss";
        }
        return "?";
    }

    // the cw tones are 2 MHz apart above the center, the noise covers the whole band at the
    // center, the gnss signals are each at their own nominal center
    RunResult RunCase(Common::ThreadPool &threadPool, const std::string &ephemerisFile, Kind kind, std::int32_t nSignals) {
        PipelineConfig config;
        config.radioDoLog = false;
        config.radioLogInterval = std::chrono::milliseconds(0);

        double center = (GnssSignalCenter(GnssSignal::gpsL1ca) + GnssSignalCenter(GnssSignal::bdsB1i)) / 2.0;
        std::int64_t nSamples = std::int64_t(duration_s * sampleRate);

        ScenarioLayout layout;
        layout.mode = ScenarioLayout::Mode::stream;

        auto device = std::make_unique<DiscardOutputDevice>();
        DiscardOutputDevice *discard = device.get();
        ScenarioLayout::Output output;
        output.sampleRate = sampleRate;
        output.nChannels = 1;
        output.centers = { center };
        output.nSamples = nSamples;
        output.device = std::move(device);
        layout.outputs.push_back(std::move(output));

        ScenarioPipeline pipeline;
        for(std::int32_t i = 0; i < nSignals; ++i) {
            SignalVariant signalV;
            double frequency = center;
            switch(kind) {
                case Kind::cw: {
                    signalV.variant = SignalVariant::Tone{};
                    frequency = center + double(i + 1) * 2e6;
                } break;
                case Kind::noise: {
                    signalV.variant = SignalVariant::Noise{ sampleRate };
                } break;
                case Kind::gnss: {
                    SignalVariant::GnssSpoofing spoofing;
                    spoofing.signal = gnssSignals[std::size_t(i)];
                    spoofing.startTime = std::chrono::sys_days{ std::chrono::year{ 2026 } / 10 / 14 } + std::chrono::hours(12);
                    spoofing.ephemerisFile = ephemerisFile;
                    spoofing.trajectory = { { 0.0, 47.4927, 19.0158, 120.0 } };
                    signalV.variant = spoofing;
                    frequency = GnssSignalCenter(spoofing.signal);
                } break;
            }

            auto [gen, rsc] = GetSignalGenerator(config, signalV, duration_s);
            gen->SetSampleRate(sampleRate);
            pipeline.resources.insert(pipeline.resources.end(), rsc.begin(), rsc.end());
            layout.events.push_back(ScenarioLayout::Event{
                0,
                0,
                0,
                nSamples,
                frequency,
                1.0 / double(nSignals),
                std::move(gen)
            });
            layout.outputs[0].events.push_back(std::size_t(i));
        }
        AddLines(layout);
        pipeline.SetLayout(std::move(layout));
        pipeline.Setup(threadPool, GetDefaultCpuThreadCount());
        Common::Defer dispose([&]() {
            pipeline.Dispose();
        });

        auto t0 = Clock::now();
        pipeline.Init();
        auto t1 = Clock::now();
        pipeline.SetStartTime(std::chrono::system_clock::now());
        pipeline.Start();
        pipeline.Authorize();
        pipeline.Join();
        auto t2 = Clock::now();

        if(std::exception_ptr error = pipeline.GetError()) {
            std::rethrow_exception(error);
        }
        Common::Assert(discard->nSamples == nSamples, std::format("the output took {} samples instead of {}", discard->nSamples, nSamples));

        return RunResult{
            std::chrono::duration<double, std::milli>(t1 - t0).count(),
            std::chrono::duration<double, std::milli>(t2 - t1).count()
        };
    }

}

int main(int argc, char **argv) {
    Common::StdLogStream logStream(std::cerr, Common::Logger::Level::Info, Common::StdLogStream::TagOptions{
        .file = false,
        .function = false
    });
    Common::Logger::AddStream(&logStream);
    Common::Defer disposeLogger([&]() {
        Common::Logger::RemoveStream(&logStream);
    });

    if(argc != 2) {
        Common::Logger::Error("usage: scgbench <ephemerisFile>");
        return 1;
    }
    std::string ephemerisFile = argv[1];

    std::time_t now = std::chrono::system_clock::to_time_t(std::chrono::system_clock::now());
    std::tm localNow{};
#ifdef _WIN32
    localtime_s(&localNow, &now);
#else
    localtime_r(&now, &localNow);
#endif
    std::ostringstream dirName;
    dirName << std::put_time(&localNow, "%Y%m%d-%H%M%S");
    std::filesystem::path dir = std::filesystem::current_path() / "output" / "generator-bench" / dirName.str();
    std::filesystem::create_directories(dir);

    std::ofstream logFile(dir / "log.txt", std::ios::binary);
    Common::Assert(bool(logFile), std::format("could not open {}", (dir / "log.txt").string()));
    Common::StdLogStream fileLogStream(logFile, Common::Logger::Level::Info, Common::StdLogStream::TagOptions{
        .colors = false,
        .file = false,
        .function = false
    });
    Common::Logger::AddStream(&fileLogStream);
    Common::Defer disposeFileLogger([&]() {
        Common::Logger::RemoveStream(&fileLogStream);
    });
    Common::Logger::Info("writing to {}", dir.string());

    Common::ThreadPool threadPool;
    threadPool.Init(4);
    Common::Defer disposePool([&]() {
        threadPool.Dispose();
    });

    std::string report = std::format(
        "sample rate {} MHz, length {} s, {} cpu threads, {} runs per case\n"
        "times in ms, run is min / median / max\n\n"
        "{:<6} {:>2} {:>9} {:>27} {:>9}\n",
        sampleRate / 1e6, duration_s, GetDefaultCpuThreadCount(), nRepeats,
        "signal", "n", "init", "run", "realtime"
    );

    bool ok = true;
    for(Kind kind : { Kind::cw, Kind::noise, Kind::gnss }) {
        for(std::int32_t nSignals : signalCounts) {
            std::vector<double> inits;
            std::vector<double> runs;
            try {
                for(std::int32_t r = 0; r < nRepeats; ++r) {
                    RunResult result = RunCase(threadPool, ephemerisFile, kind, nSignals);
                    Common::Logger::Info("{} x{} run {}: init {:.0f} ms, run {:.0f} ms", KindName(kind), nSignals, r, result.init_ms, result.run_ms);
                    inits.push_back(result.init_ms);
                    runs.push_back(result.run_ms);
                }
            }
            catch(const std::exception &e) {
                Common::Logger::Error("{} x{} failed:\n{}", KindName(kind), nSignals, e.what());
                report += std::format("{:<6} {:>2} failed\n", KindName(kind), nSignals);
                ok = false;
                continue;
            }
            std::sort(inits.begin(), inits.end());
            std::sort(runs.begin(), runs.end());
            double median_ms = runs[runs.size() / 2];
            report += std::format(
                "{:<6} {:>2} {:>9.0f} {:>9.0f}{:>9.0f}{:>9.0f} {:>8.2f}x\n",
                KindName(kind), nSignals, inits[inits.size() / 2],
                runs.front(), median_ms, runs.back(),
                duration_s * 1000.0 / median_ms
            );
        }
    }

    std::ofstream reportFile(dir / "report.txt", std::ios::binary);
    reportFile << report;
    Common::Assert(bool(reportFile), std::format("could not write {}", (dir / "report.txt").string()));
    Common::Logger::Info("\n{}", report);
    return ok ? 0 : 1;
}
