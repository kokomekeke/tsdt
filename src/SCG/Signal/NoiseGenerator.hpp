#pragma once
#include <memory>
#include <span>
#include "SCG/Utility/NoiseBuffer.hpp"
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    struct NoiseGenerator : public SignalGenerator {
        struct Impl;
        std::unique_ptr<Impl> impl;

        double sampleRate;
        double span;
        double psd; // linear power per Hz relative to full scale

        NoiseGenerator();
        ~NoiseGenerator();

        void Setup(double span_, double psd_, const NoiseBuffer &buffer, unsigned int seed_);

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
