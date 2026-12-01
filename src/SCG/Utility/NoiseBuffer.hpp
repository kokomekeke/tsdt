#pragma once
#include <cstddef>
#include <span>
#include <vector>
#include "SCG/Scenario/Sample.hpp"

namespace Sagax::SCG {

    // normally distributed numbers that the noise is read from. the real parts come from the
    // first half, the imaginary parts from the second half. a run of white samples starts at an
    // offset into each half and walks it, wrapping around. it is only read once made, so the
    // workers share it
    struct NoiseBuffer {
        std::vector<SCGSampleBase> normals;
        std::size_t half;
        std::size_t mask; // half - 1, offsets are masked with it

        // size is a power of 2
        NoiseBuffer(std::size_t size, unsigned int seed);

        // writes the white samples [first, first + out.size()) of the run at the offsets, scaled by sigma
        void Write(std::size_t offReal, std::size_t offImag, std::size_t first, SCGSampleBase sigma, std::span<SCGSample> out) const;
        // adds them to out
        void Add(std::size_t offReal, std::size_t offImag, std::size_t first, SCGSampleBase sigma, std::span<SCGSample> out) const;
    };

}
