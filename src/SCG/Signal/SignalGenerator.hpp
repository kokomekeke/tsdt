#pragma once
#include <algorithm>
#include <span>
#include "SCG/Scenario/Sample.hpp"

namespace Sagax::SCG {

    // a generator plays one event. the order of the calls is SetSampleRate, Init, Start, then Read and
    // Generate for each block of the event, Stop, Dispose.
    // io generators take their samples from a file in Read and finish them in Generate. cpu generators
    // make their samples in Generate. Read and Generate of the same generator can run at the same time
    // for different blocks, so they share no state
    struct SignalGenerator {
        enum class WorkType { cpu, io };

        virtual ~SignalGenerator() = default;

        virtual WorkType GetWorkType() = 0;
        // the rate of the output the event plays on
        virtual void SetSampleRate(double sampleRate_) = 0;
        // the rate of the samples Read and Generate give, valid after Init
        virtual double GetSampleRate() = 0;

        virtual void Init() = 0;
        virtual void Dispose() = 0;
        virtual void Start() = 0;
        virtual void Stop() = 0;

        // io only, fills buf with the next samples
        virtual void Read(std::span<SCGSample> buf) = 0;
        // io: turns the samples Read put into buf into the signal. cpu: fills buf with the next samples
        virtual void Generate(std::span<SCGSample> buf) = 0;
    };

    inline void FillZero(std::span<SCGSample> buf) {
        std::fill(buf.begin(), buf.end(), SCGSample{ SCGSampleBase(0.0), SCGSampleBase(0.0) });
    }

}
