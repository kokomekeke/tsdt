#include <bit>
#include <random>
#include "Common/Assert.hpp"
#include "NoiseBuffer.hpp"

namespace Sagax::SCG {

    NoiseBuffer::NoiseBuffer(std::size_t size, unsigned int seed) {
        Common::Assert(size >= 2 && std::has_single_bit(size), "the noise buffer size must be a power of 2");
        normals.resize(size);
        half = size / 2;
        mask = half - 1;

        std::mt19937 gen(seed);
        std::normal_distribution<SCGSampleBase> dist(SCGSampleBase(0.0), SCGSampleBase(1.0));
        for(auto &x : normals) {
            x = dist(gen);
        }
    }

    void NoiseBuffer::Write(std::size_t offReal, std::size_t offImag, std::size_t first, SCGSampleBase sigma, std::span<SCGSample> out) const {
        const SCGSampleBase *re = normals.data();
        const SCGSampleBase *im = normals.data() + half;
        std::size_t r = offReal + first;
        std::size_t i = offImag + first;
        for(auto &s : out) {
            s = SCGSample{ re[r & mask] * sigma, im[i & mask] * sigma };
            ++r;
            ++i;
        }
    }

    void NoiseBuffer::Add(std::size_t offReal, std::size_t offImag, std::size_t first, SCGSampleBase sigma, std::span<SCGSample> out) const {
        const SCGSampleBase *re = normals.data();
        const SCGSampleBase *im = normals.data() + half;
        std::size_t r = offReal + first;
        std::size_t i = offImag + first;
        for(auto &s : out) {
            s += SCGSample{ re[r & mask] * sigma, im[i & mask] * sigma };
            ++r;
            ++i;
        }
    }

}
