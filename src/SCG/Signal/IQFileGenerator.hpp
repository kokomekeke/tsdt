#pragma once
#include <memory>
#include <span>
#include <string>
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    // plays the first channel of the file at the rate of the file
    struct IQFileGenerator : public SignalGenerator {
        struct Impl;
        std::unique_ptr<Impl> impl;

        std::string fileName;
        bool loop = true;
        double sampleRate;

        IQFileGenerator();
        ~IQFileGenerator();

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
