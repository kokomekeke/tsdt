#pragma once
#include <span>
#include "SCG/Scenario/SignalVariant.hpp"
#include "Gnss.hpp"
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    // the engine is opened in Init, which builds the sky. it generates with one thread, so it keeps up
    // only as long as it is faster than real time
    struct GnssSpoofingGenerator : public SignalGenerator {
        GnssEngine engine;

        SignalVariant::GnssSpoofing spoofing;
        double duration_s;
        double sampleRate;
        bool isOpen = false;

        // duration_s is how long the signal plays, past it the generator gives silence
        void Setup(const SignalVariant::GnssSpoofing &spoofing_, double duration_s_);

        WorkType GetWorkType() override;
        void SetSampleRate(double sampleRate_) override;
        double GetSampleRate() override;
        void Init() override;
        void Dispose() override;
        void Start() override;
        void Stop() override;
        void Read(std::span<SCGSample> buf) override;
        void Generate(std::span<SCGSample> buf) override;
    };

}
