#pragma once
#include <span>
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    struct ZeroGenerator : public SignalGenerator {
        double sampleRate;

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
