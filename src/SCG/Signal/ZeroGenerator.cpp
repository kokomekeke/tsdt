#include "Common/Assert.hpp"
#include "ZeroGenerator.hpp"

namespace Sagax::SCG {

    ZeroGenerator::WorkType ZeroGenerator::GetWorkType() {
        return WorkType::cpu;
    }

    void ZeroGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    double ZeroGenerator::GetSampleRate() {
        return sampleRate;
    }

    void ZeroGenerator::Init([[maybe_unused]] std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
    }

    void ZeroGenerator::Dispose() {
    }

    void ZeroGenerator::Start() {
    }

    void ZeroGenerator::Stop() {
    }

    void ZeroGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "zero generator has no read");
    }

    void ZeroGenerator::GenerateSequential([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::span<SCGSample> buf) {
    }

    void ZeroGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, std::span<SCGSample> buf) {
        FillZero(buf);
    }

}
