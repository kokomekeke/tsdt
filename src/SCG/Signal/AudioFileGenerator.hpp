#pragma once
#include <memory>
#include <span>
#include <string>
#include "SSG/Modulators/Analog.hpp"
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    // plays the file in a loop, modulated, at the rate of the file
    struct AudioFileGenerator : public SignalGenerator {
        struct Impl;
        std::unique_ptr<Impl> impl;

        std::string fileName;
        std::unique_ptr<SSG::Modulators::AnalogModulator<SCGSampleBase>> mod;
        double sampleRate;

        AudioFileGenerator();
        ~AudioFileGenerator();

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
