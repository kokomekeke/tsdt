#include "Common/Assert.hpp"
#include "GnssSpoofingGenerator.hpp"

namespace Sagax::SCG {

    void GnssSpoofingGenerator::Setup(const SignalVariant::GnssSpoofing &spoofing_, double duration_s_) {
        spoofing = spoofing_;
        duration_s = duration_s_;
    }

    GnssSpoofingGenerator::WorkType GnssSpoofingGenerator::GetWorkType() {
        return WorkType::cpu;
    }

    void GnssSpoofingGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    double GnssSpoofingGenerator::GetSampleRate() {
        return sampleRate;
    }

    void GnssSpoofingGenerator::Init() {
        engine.Open(spoofing, sampleRate, duration_s, 1);
        isOpen = true;
    }

    void GnssSpoofingGenerator::Dispose() {
        if(isOpen) {
            engine.Close();
            isOpen = false;
        }
    }

    void GnssSpoofingGenerator::Start() {
    }

    void GnssSpoofingGenerator::Stop() {
    }

    void GnssSpoofingGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "gnss generator has no read");
    }

    void GnssSpoofingGenerator::Generate(std::span<SCGSample> buf) {
        std::size_t nRead = engine.Read(buf.data(), buf.size());
        // a read shorter than asked for is the end of the signal
        FillZero(buf.subspan(nRead));
    }

}
