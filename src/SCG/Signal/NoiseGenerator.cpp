#include <algorithm>
#include <cmath>
#include <random>
#include <vector>
#include "Common/Assert.hpp"
#include "SSG/Math/Filters.hpp"
#include "SCG/Utility/NoiseBuffer.hpp"
#include "NoiseGenerator.hpp"

namespace Sagax::SCG {

    // old noise generator, white noise at the rate span that the pipeline resampled to the rate of
    // the output. the resampler was too slow for wide spans
    //
    // struct NoiseGenerator::Impl {
    //     unsigned int seed;
    //     std::mt19937 gen;
    //     std::vector<SCGSampleBase> buf; // pre generated random number buffer
    // };
    //
    // void NoiseGenerator::Setup(double span_, double psd_, std::size_t bufSize, unsigned int seed_) {
    //     span = span_;
    //     psd = psd_;
    //     impl->seed = seed_;
    //     impl->gen.seed(seed_);
    //     impl->buf.resize(bufSize);
    //
    //     std::normal_distribution<SCGSampleBase> dist(SCGSampleBase(0.0), SCGSampleBase(1.0));
    //     for(std::size_t i = 0; i < bufSize; ++i) {
    //         impl->buf[i] = dist(impl->gen);
    //     }
    // }
    //
    // double NoiseGenerator::GetSampleRate() {
    //     return span;
    // }
    //
    // void NoiseGenerator::Init() {
    // }
    //
    // void NoiseGenerator::Start() {
    //     impl->gen.seed(impl->seed); // do this for every run so that we always generate the same output
    // }
    //
    // void NoiseGenerator::Generate(std::span<SCGSample> buf) {
    //     // the samples are at the rate span, so the noise fills a band of width span with
    //     // the density psd
    //     double sigma = std::sqrt(psd * span / 2.0);
    //     for(auto &s : buf) {
    //         auto z0 = SCGSampleBase(impl->buf[impl->gen() % impl->buf.size()] * sigma);
    //         auto z1 = SCGSampleBase(impl->buf[impl->gen() % impl->buf.size()] * sigma);
    //         s = SCGSample{ z0, z1 };
    //     }
    // }

    // white noise at the rate of the output, lowpassed to span by a fir with a transition of 5% of the rate.
    // the white noise of a block is read from the noise buffer at a random offset into each half, drawn
    // per block. a block is filtered with the taps.size() - 1 white samples before it, kept in its slot
    // by GenerateSequential, so the blocks filter on their own.
    // the white noise has the density psd over the whole rate, the filter passes the band of
    // width span at a gain of 1, so the band has the density psd and the power psd * span
    struct NoiseGenerator::Impl {
        // as a fraction of the nyquist rate, so 0.1 is 5% of the rate
        static constexpr double transitionWidth = 0.1;
        static constexpr double stopbandAttenuationDb = 80.0;

        struct Slot {
            // the white samples before the block
            std::vector<SCGSample> hold;
            std::size_t offReal;
            std::size_t offImag;
        };

        const NoiseBuffer *buffer;
        unsigned int seed;
        std::mt19937 gen;
        SCGSampleBase sigma;
        std::vector<SCGSampleBase> taps;
        std::vector<Slot> slots;
        // the last taps.size() - 1 white samples so far
        std::vector<SCGSample> hold;
        // the white samples of a block, its hold followed by its own, one per worker
        std::vector<std::vector<SCGSample>> white;
    };

    namespace {
        // white samples of the next n at the offsets, keeps the last of them in hold
        void Advance(NoiseGenerator::Impl &impl, std::size_t n, std::size_t offReal, std::size_t offImag) {
            std::size_t nHold = impl.hold.size();
            if(n >= nHold) {
                impl.buffer->Write(offReal, offImag, n - nHold, impl.sigma, std::span(impl.hold));
            } else {
                std::copy(impl.hold.begin() + std::ptrdiff_t(n), impl.hold.end(), impl.hold.begin());
                impl.buffer->Write(offReal, offImag, 0, impl.sigma, std::span(impl.hold).last(n));
            }
        }
    }

    NoiseGenerator::NoiseGenerator() : impl(std::make_unique<Impl>()) {
    }

    NoiseGenerator::~NoiseGenerator() = default;

    void NoiseGenerator::Setup(double span_, double psd_, const NoiseBuffer &buffer, unsigned int seed_) {
        span = span_;
        psd = psd_;
        impl->buffer = &buffer;
        impl->seed = seed_;
    }

    NoiseGenerator::WorkType NoiseGenerator::GetWorkType() {
        return WorkType::cpu;
    }

    void NoiseGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    double NoiseGenerator::GetSampleRate() {
        return sampleRate;
    }

    void NoiseGenerator::Init(std::int32_t nSlots, std::int32_t nWorkers) {
        impl->sigma = SCGSampleBase(std::sqrt(psd * sampleRate / 2.0));
        // a span as wide as the rate fills the whole band, there is nothing to filter
        if(span >= sampleRate) {
            impl->taps.assign(1, SCGSampleBase(1.0));
        } else {
            impl->taps = SSG::Math::Filters::GenerateKaiserWindow<SCGSampleBase>(Impl::transitionWidth, Impl::stopbandAttenuationDb);
            SSG::Math::Filters::GenerateLowpass(std::span(impl->taps), float(span / sampleRate / 2.0));
        }
        std::size_t nHold = impl->taps.size() - 1;
        impl->hold.resize(nHold);
        impl->slots.resize(std::size_t(nSlots));
        for(auto &slot : impl->slots) {
            slot.hold.resize(nHold);
        }
        impl->white.resize(std::size_t(nWorkers));
    }

    void NoiseGenerator::Dispose() {
        impl->taps.clear();
        impl->hold.clear();
        impl->slots.clear();
        impl->white.clear();
    }

    void NoiseGenerator::Start() {
        impl->gen.seed(impl->seed); // do this for every run so that we always generate the same output
        // the samples held before the first block are noise too, so the output starts at its full level
        std::size_t offReal = std::size_t(impl->gen()) & impl->buffer->mask;
        std::size_t offImag = std::size_t(impl->gen()) & impl->buffer->mask;
        Advance(*impl, impl->hold.size(), offReal, offImag);
    }

    void NoiseGenerator::Stop() {
    }

    void NoiseGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "noise generator has no read");
    }

    void NoiseGenerator::GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) {
        auto &slot = impl->slots[std::size_t(seq) % impl->slots.size()];
        std::copy(impl->hold.begin(), impl->hold.end(), slot.hold.begin());
        slot.offReal = std::size_t(impl->gen()) & impl->buffer->mask;
        slot.offImag = std::size_t(impl->gen()) & impl->buffer->mask;
        Advance(*impl, buf.size(), slot.offReal, slot.offImag);
    }

    void NoiseGenerator::GenerateParallel(std::int64_t seq, std::int32_t workerId, std::span<SCGSample> buf) {
        const auto &slot = impl->slots[std::size_t(seq) % impl->slots.size()];
        auto &white = impl->white[std::size_t(workerId)];
        std::size_t nHold = slot.hold.size();
        std::size_t n = buf.size();
        white.resize(nHold + n);
        std::copy(slot.hold.begin(), slot.hold.end(), white.begin());
        impl->buffer->Write(slot.offReal, slot.offImag, 0, impl->sigma, std::span(white).subspan(nHold));
        // the taps are symmetric, so sample i is the sum of taps[k] * white[i + k]. the real and the
        // imaginary parts are filtered as one run of floats
        FillZero(buf);
        auto *out = (SCGSampleBase *)buf.data();
        for(std::size_t k = 0; k < impl->taps.size(); ++k) {
            SCGSampleBase tap = impl->taps[k];
            const auto *in = (const SCGSampleBase *)(white.data() + k);
            for(std::size_t j = 0; j < 2 * n; ++j) {
                out[j] += tap * in[j];
            }
        }
    }

}
