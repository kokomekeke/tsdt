#include "Common/Assert.hpp"
#include "PulseGenerator.hpp"

namespace Sagax::SCG {

    PulseGenerator::WorkType PulseGenerator::GetWorkType() {
        return WorkType::cpu;
    }

    void PulseGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    double PulseGenerator::GetSampleRate() {
        return sampleRate;
    }

    void PulseGenerator::Init([[maybe_unused]] std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
    }

    void PulseGenerator::Dispose() {
        waveBuf.clear();
        waveBuf.shrink_to_fit();
    }

    void PulseGenerator::Start() {
        gen.ampl = 0.5;
        gen.freq = rate;
        gen.offset = 0.5;
        gen.duty = duty;
        gen.Reset();
    }

    void PulseGenerator::Stop() {
    }

    void PulseGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "pulse generator has no read");
    }

    void PulseGenerator::GenerateSequential([[maybe_unused]] std::int64_t seq, std::span<SCGSample> buf) {
        waveBuf.assign(buf.size(), SCGSampleBase(0.0));
        gen.Process(sampleRate, waveBuf);
        for(std::size_t i = 0; i < buf.size(); ++i) {
            buf[i] = SCGSample{ waveBuf[i], SCGSampleBase(0.0) };
        }
    }

    void PulseGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
