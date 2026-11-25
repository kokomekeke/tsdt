#pragma once
#include <span>
#include <vector>
#include "SCG/Scenario/SignalVariant.hpp"
#include "Gnss.hpp"
#include "SignalGenerator.hpp"

namespace Sagax::SCG {

    // the engine is opened in Init, which builds the sky. GenerateSequential plans the samples of the
    // block into its slot, GenerateParallel synthesizes them
    struct GnssSpoofingGenerator : public SignalGenerator {
        struct Slot {
            GnssPlan plan;
            std::size_t nPlanned;
        };

        GnssEngine engine;
        std::vector<Slot> slots;
        std::vector<GnssScratch> scratches; // one per worker

        SignalVariant::GnssSpoofing spoofing;
        double duration_s;
        double sampleRate;
        bool isOpen = false;

        // duration_s is how long the signal plays, past it the generator gives silence
        void Setup(const SignalVariant::GnssSpoofing &spoofing_, double duration_s_);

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
