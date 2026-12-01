#include <cmath>
#include "Common/Ratio.hpp"
#include "SignalFile.hpp"

namespace Sagax::SCG {

    namespace {

        constexpr float resamplerBandwidth = 0.9f;
        constexpr float resamplerAttenuation = 150.f;

        std::uint64_t ToMillihertz(double sampleRate) {
            Common::Assert(sampleRate > 0.0, "sample rate has to be positive");
            return std::uint64_t(std::llround(sampleRate * 1000.0));
        }
    }

    void FileResampler::Init(double fileSampleRate, double outputSampleRate) {
        Common::Ratio ratio(ToMillihertz(outputSampleRate), ToMillihertz(fileSampleRate));
        num = ratio.GetNumerator();
        den = ratio.GetDenominator();
        resample = !(ratio == Common::Ratio(1, 1));
        warmup = 0;
        lead = 0;
        if(!resample) {
            return;
        }
        SSG::Resampler::Resampler<SCGSample> probe(ratio, resamplerBandwidth, resamplerAttenuation);
        warmup = probe.GetWarmup();
        // the resampler holds at most what its filters span
        std::uint64_t bound = std::uint64_t(std::ceil((double(warmup) + 1.0) * ratio.As<double>())) + 1;
        lead = (bound * den + num - 1) / num;
    }

    void FileResampler::Dispose() {
        resampler.reset();
        queue = std::vector<SCGSample>();
    }

    void FileResampler::Start() {
        q = 0;
        r = 0;
        nInTotal = 0;
        queue.clear();
        if(!resample) {
            return;
        }
        resampler = std::make_unique<SSG::Resampler::Resampler<SCGSample>>(Common::Ratio(num, den), resamplerBandwidth, resamplerAttenuation);
        std::vector<SCGSample> zeros(warmup, SCGSample{ SCGSampleBase(0.0), SCGSampleBase(0.0) });
        resampler->Process(zeros);
    }

    std::size_t FileResampler::CountInput(std::size_t nOut) {
        if(!resample) {
            return nOut;
        }
        r += std::uint64_t(nOut) * den;
        q += r / num;
        r %= num;
        std::uint64_t total = q + (r > 0 ? 1 : 0) + lead;
        std::size_t nIn = std::size_t(total - nInTotal);
        nInTotal = total;
        return nIn;
    }

    void FileResampler::Process(std::span<const SCGSample> in, std::span<SCGSample> out) {
        std::span<const SCGSample> made = resampler->Process(in);
        queue.insert(queue.end(), made.begin(), made.end());
        Common::Assert(queue.size() >= out.size(), "the resampler gave fewer samples than the block needs");
        std::copy_n(queue.begin(), out.size(), out.begin());
        queue.erase(queue.begin(), queue.begin() + std::ptrdiff_t(out.size()));
    }

}
