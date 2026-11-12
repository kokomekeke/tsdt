#include <algorithm>
#include "Common/Assert.hpp"
#include "ToneGenerator.hpp"

namespace Sagax::SCG {

    ToneGenerator::WorkType ToneGenerator::GetWorkType() {
        return WorkType::cpu;
    }

    void ToneGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    double ToneGenerator::GetSampleRate() {
        return sampleRate;
    }

    void ToneGenerator::Init() {
    }

    void ToneGenerator::Dispose() {
    }

    void ToneGenerator::Start() {
    }

    void ToneGenerator::Stop() {
    }

    void ToneGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "tone generator has no read");
    }

    void ToneGenerator::Generate(std::span<SCGSample> buf) {
        std::fill(buf.begin(), buf.end(), SCGSample{ SCGSampleBase(1.0), SCGSampleBase(0.0) });
    }

}
