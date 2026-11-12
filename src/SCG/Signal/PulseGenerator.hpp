#pragma once
#include <span>
#include <vector>
#include "SSG/Modulators/Waveforms.hpp"
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    struct PulseGenerator : public SignalGenerator {
        SSG::Modulators::SquareGenerator<SCGSampleBase> gen;

        double sampleRate;
        double rate;
        double duty;
        std::vector<SCGSampleBase> waveBuf;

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
