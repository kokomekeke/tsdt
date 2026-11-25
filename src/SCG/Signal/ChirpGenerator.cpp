#include "Common/Assert.hpp"
#include "ChirpGenerator.hpp"

namespace Sagax::SCG {

    ChirpGenerator::WorkType ChirpGenerator::GetWorkType() {
        return WorkType::cpu;
    }

    void ChirpGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    double ChirpGenerator::GetSampleRate() {
        return sampleRate;
    }

    void ChirpGenerator::Init([[maybe_unused]] std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
    }

    void ChirpGenerator::Dispose() {
        waveBuf.clear();
        waveBuf.shrink_to_fit();
    }

    void ChirpGenerator::Start() {
        gen.ampl = span / 2.0;
        gen.freq = rate;
        gen.offset = 0.0;
        mod.freq = 0.0;
        mod.ampl = 1.0;
        mod.deviation = 1.0;
        gen.Reset();
        mod.Reset();
    }

    void ChirpGenerator::Stop() {
    }

    void ChirpGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "chirp generator has no read");
    }

    void ChirpGenerator::GenerateSequential([[maybe_unused]] std::int64_t seq, std::span<SCGSample> buf) {
        FillZero(buf);
        waveBuf.assign(buf.size(), SCGSampleBase(0.0));
        gen.Process(sampleRate, waveBuf);
        mod.Process(sampleRate, waveBuf, buf);
    }

    void ChirpGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
