#pragma once
#include <cstddef>
#include <memory>
#include "SCG/Scenario/Sample.hpp"
#include "SCG/Scenario/SignalVariant.hpp"

namespace Sagax::SCG {

    // the nominal center of a gnss signal. glonass is fdma, for it this is the center of
    // the band and the satellites sit at offsets from it
    double GnssSignalCenter(SignalVariant::GnssSpoofing::Signal signal);

    // samples of the signal GnssEngine::Plan took, GnssEngine::Synthesize makes them
    struct GnssPlan {
        struct Impl;
        std::unique_ptr<Impl> impl;

        GnssPlan();
        ~GnssPlan();
        GnssPlan(GnssPlan &&other);
        GnssPlan &operator=(GnssPlan &&other);
    };

    // the buffers of GnssEngine::Synthesize
    struct GnssScratch {
        struct Impl;
        std::unique_ptr<Impl> impl;

        GnssScratch();
        ~GnssScratch();
        GnssScratch(GnssScratch &&other);
        GnssScratch &operator=(GnssScratch &&other);
    };

    // the ssp engine generating one gnss spoofing signal as complex baseband around
    // GnssSignalCenter. a build without the engine asserts on Open
    struct GnssEngine {
        struct Impl;
        std::unique_ptr<Impl> impl;

        GnssEngine();
        ~GnssEngine();

        // the signal runs for duration_s, the last waypoint is held until then.
        // sampleRate_hz has to be whole khz. nThreads 0 lets openmp choose
        void Open(const SignalVariant::GnssSpoofing &spoofing, double sampleRate_hz, double duration_s, int nThreads);
        // blocks until n samples are generated, fewer once the signal is over
        std::size_t Read(SCGSample *out, std::size_t n);
        // Plan takes the next n samples into plan, fewer once the signal is over, and returns their count. the
        // calls go in the order of the samples. Synthesize writes the samples of a plan to out, it can run at
        // the same time as Plan and as other Synthesize calls with their own plan and scratch. Read does not
        // mix with Plan
        std::size_t Plan(std::size_t n, GnssPlan &plan);
        void Synthesize(const GnssPlan &plan, GnssScratch &scratch, SCGSample *out);
        void Close();
    };

}
