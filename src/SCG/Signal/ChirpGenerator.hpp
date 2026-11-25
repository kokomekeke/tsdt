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
        void Init(std::int32_t nSlots, std::int32_t nWorkers) override;
        void Dispose() override;
        void Start() override;
        void Stop() override;
        void Read(std::span<SCGSample> buf) override;
        void GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) override;
        void GenerateParallel(std::int64_t seq, std::int32_t workerId, std::span<SCGSample> buf) override;
    };

}
