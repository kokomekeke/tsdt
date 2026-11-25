#include <algorithm>
#include <bit>
#include <cmath>
#include <random>
#include <vector>
#include "Common/Assert.hpp"
#include "SSG/Math/Fft.hpp"
#include "SSG/Math/Filters.hpp"
#include "SSG/Math/Math.hpp"
#include "SSG/Math/Window.hpp"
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

    // white noise at the rate of the output, lowpassed to span by overlap-save fast convolution.
    // a block of nFft samples is the nHold samples kept from the block before, followed by nHop
    // new ones. the filter has nHold + 1 taps, so the last nHop samples of the circular
    // convolution of a block equal the linear convolution, and those are the output.
    // the white noise has the density psd over the whole rate, the filter passes the band of
    // width span at a gain of 1, so the band has the density psd and the power psd * span
    struct NoiseGenerator::Impl {
        static constexpr std::size_t nFft = std::size_t(1) << 15;
        static constexpr std::size_t nHop = nFft / 2;
        static constexpr std::size_t nHold = nFft - nHop;
        static constexpr double stopbandAttenuationDb = 80.0;

        unsigned int seed;
        std::mt19937 gen;
        std::vector<SCGSampleBase> normals; // pre generated random number buffer
        std::size_t mask; // normals.size() - 1
        // where the real and the imaginary parts are in normals
        std::size_t iReal;
        std::size_t iImag;
        SSG::Math::Fft<SCGSample> fft;
        // spectrum of the filter, times nFft * nFft. Fft divides by nFft, so a forward transform
        // of the block, this and the inverse through the conjugate give the convolution unscaled
        std::vector<SCGSample> response;
        std::vector<SCGSample> block;
        std::vector<SCGSample> spectrum;
        std::vector<SCGSample> filtered;
        // the next sample of filtered to give out, nFft when there is none
        std::size_t iFiltered;
    };

    namespace {
        // the real and the imaginary parts walk normals, each with a random odd stride drawn per call
        void FillWhite(NoiseGenerator::Impl &impl, double sigma, std::span<SCGSample> buf) {
            std::size_t strideReal = std::size_t(impl.gen()) | 1;
            std::size_t strideImag = std::size_t(impl.gen()) | 1;
            auto scale = SCGSampleBase(sigma);
            for(auto &s : buf) {
                impl.iReal = (impl.iReal + strideReal) & impl.mask;
                impl.iImag = (impl.iImag + strideImag) & impl.mask;
                s = SCGSample{ impl.normals[impl.iReal] * scale, impl.normals[impl.iImag] * scale };
            }
        }
    }

    NoiseGenerator::NoiseGenerator() : impl(std::make_unique<Impl>()) {
    }

    NoiseGenerator::~NoiseGenerator() = default;

    void NoiseGenerator::Setup(double span_, double psd_, std::size_t bufSize, unsigned int seed_) {
        span = span_;
        psd = psd_;
        Common::Assert(std::has_single_bit(bufSize), "the noise buffer size must be a power of 2");
        impl->seed = seed_;
        impl->gen.seed(seed_);
        impl->normals.resize(bufSize);
        impl->mask = bufSize - 1;

        std::normal_distribution<SCGSampleBase> dist(SCGSampleBase(0.0), SCGSampleBase(1.0));
        for(std::size_t i = 0; i < bufSize; ++i) {
            impl->normals[i] = dist(impl->gen);
        }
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

    void NoiseGenerator::Init([[maybe_unused]] std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
        const SCGSample zero{ SCGSampleBase(0.0), SCGSampleBase(0.0) };
        // a span wider than the rate fills the whole band, the cutoff of 0.5 makes the filter a delta
        float cutoff = float(std::min(span / sampleRate, 1.0) / 2.0);
        std::vector<SCGSample> taps(Impl::nHold + 1, SCGSample{ SCGSampleBase(1.0), SCGSampleBase(0.0) });
        SSG::Math::WinKaiser(std::span(taps), 0.1102 * (Impl::stopbandAttenuationDb - 8.7));
        SSG::Math::Filters::GenerateLowpass(std::span(taps), cutoff);

        impl->fft.Init(Impl::nFft);
        impl->block.assign(Impl::nFft, zero);
        std::copy(taps.begin(), taps.end(), impl->block.begin());
        impl->response.resize(Impl::nFft);
        impl->fft.Process(std::span(impl->block), std::span(impl->response));
        auto scale = SCGSampleBase(double(Impl::nFft) * double(Impl::nFft));
        SSG::Math::MulC(std::span(impl->response), SCGSample{ scale, SCGSampleBase(0.0) });

        impl->spectrum.resize(Impl::nFft);
        impl->filtered.resize(Impl::nFft);
    }

    void NoiseGenerator::Dispose() {
        impl->fft.Dispose();
    }

    void NoiseGenerator::Start() {
        impl->gen.seed(impl->seed); // do this for every run so that we always generate the same output
        impl->iReal = 0;
        impl->iImag = 0;
        // the samples held before the first block are noise too, so the output starts at its full level
        FillWhite(*impl, std::sqrt(psd * sampleRate / 2.0), std::span(impl->block).first(Impl::nHold));
        impl->iFiltered = Impl::nFft;
    }

    void NoiseGenerator::Stop() {
    }

    void NoiseGenerator::Read([[maybe_unused]] std::span<SCGSample> buf) {
        Common::Assert(false, "noise generator has no read");
    }

    void NoiseGenerator::GenerateSequential([[maybe_unused]] std::int64_t seq, std::span<SCGSample> buf) {
        double sigma = std::sqrt(psd * sampleRate / 2.0);
        auto block = std::span(impl->block);
        auto spectrum = std::span(impl->spectrum);
        auto filtered = std::span(impl->filtered);
        std::size_t n = 0;
        while(n < buf.size()) {
            if(impl->iFiltered == Impl::nFft) {
                FillWhite(*impl, sigma, block.subspan(Impl::nHold));
                impl->fft.Process(block, spectrum);
                SSG::Math::MulV(spectrum, std::span<const SCGSample>(impl->response));
                for(auto &s : spectrum) {
                    s = std::conj(s);
                }
                impl->fft.Process(spectrum, filtered);
                std::copy(block.end() - std::ptrdiff_t(Impl::nHold), block.end(), block.begin());
                impl->iFiltered = Impl::nFft - Impl::nHop;
            }
            std::size_t count = std::min(buf.size() - n, Impl::nFft - impl->iFiltered);
            for(std::size_t i = 0; i < count; ++i) {
                buf[n + i] = std::conj(filtered[impl->iFiltered + i]);
            }
            impl->iFiltered += count;
            n += count;
        }
    }

    void NoiseGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
