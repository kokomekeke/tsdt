#pragma once
#include <span>
#include <vector>
#include "SSG/Modulators/Analog.hpp"
#include "SSG/Modulators/Waveforms.hpp"
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    struct ChirpGenerator : public SignalGenerator {
        SSG::Modulators::SawGenerator<SCGSampleBase> gen;
        SSG::Modulators::FMModulator<SCGSampleBase> mod;

        double sampleRate;
        double span;
        double rate;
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
