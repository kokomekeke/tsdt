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
        void Init(std::int32_t nSlots, std::int32_t nWorkers) override;
        void Dispose() override;
        void Start() override;
        void Stop() override;
        void Read(std::span<SCGSample> buf) override;
        void GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) override;
        void GenerateParallel(std::int64_t seq, std::int32_t workerId, std::span<SCGSample> buf) override;
    };

}
