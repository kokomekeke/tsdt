#include <cmath>
#include "Common/Assert.hpp"
#include "GnssSpoofingGenerator.hpp"

namespace Sagax::SCG {

    void GnssSpoofingGenerator::Setup(const SignalVariant::GnssSpoofing &spoofing_, double duration_s_) {
        spoofing = spoofing_;
        duration_s = duration_s_;
    }

    void GnssSpoofingGenerator::SetupNoise(const NoiseBuffer &buffer, double psd, unsigned int seed) {
        noiseBuffer = &buffer;
        noisePsd = psd;
        noiseSeed = seed;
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

    void GnssSpoofingGenerator::Init(std::int32_t nSlots, std::int32_t nWorkers) {
        engine.Open(spoofing, sampleRate, duration_s, 1);
        // the noise fills the whole rate, its power is split evenly over the real and the imaginary parts
        if(noiseBuffer) {
            noiseSigma = SCGSampleBase(std::sqrt(noisePsd * sampleRate / 2.0));
        }
        isOpen = true;
        slots.resize(std::size_t(nSlots));
        scratches.resize(std::size_t(nWorkers));
    }

    void GnssSpoofingGenerator::Dispose() {
        if(isOpen) {
            engine.Close();
            isOpen = false;
        }
        slots.clear();
        scratches.clear();
    }

    void GnssSpoofingGenerator::Start() {
        noiseGen.seed(noiseSeed); // do this for every run so that we always generate the same output
    }

    void GnssSpoofingGenerator::Stop() {
    }

    void GnssSpoofingGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "gnss generator has no read");
    }

    void GnssSpoofingGenerator::GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) {
        Slot &slot = slots[std::size_t(seq) % slots.size()];
        slot.nPlanned = engine.Plan(buf.size(), slot.plan);
        if(noiseBuffer) {
            slot.offReal = std::size_t(noiseGen()) & noiseBuffer->mask;
            slot.offImag = std::size_t(noiseGen()) & noiseBuffer->mask;
        }
    }

    void GnssSpoofingGenerator::GenerateParallel(std::int64_t seq, std::int32_t workerId, std::span<SCGSample> buf) {
        Slot &slot = slots[std::size_t(seq) % slots.size()];
        engine.Synthesize(slot.plan, scratches[std::size_t(workerId)], buf.data());
        if(noiseBuffer) {
            noiseBuffer->Add(slot.offReal, slot.offImag, 0, noiseSigma, buf.first(slot.nPlanned));
        }
        // a plan shorter than the block is the end of the signal
        FillZero(buf.subspan(slot.nPlanned));
    }

}
