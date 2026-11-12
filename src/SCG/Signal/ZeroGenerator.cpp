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

    void ZeroGenerator::Init() {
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

    void ZeroGenerator::Generate(std::span<SCGSample> buf) {
        FillZero(buf);
    }

}
