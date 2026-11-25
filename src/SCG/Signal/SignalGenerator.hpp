#pragma once
#include <algorithm>
#include <cstdint>
#include <span>
#include "SCG/Scenario/Sample.hpp"

namespace Sagax::SCG {

    // a generator plays one event. the order of the calls is SetSampleRate, Init, Start, then Read,
    // GenerateSequential and GenerateParallel for each block of the event, Stop, Dispose.
    // a block is given by its seq, its state lives in slot seq % nSlots of the generator. a block is done
    // before the block nSlots later is given.
    // io generators take their samples from a file in Read and finish them in the generate calls. cpu
    // generators make their samples in the generate calls.
    // Read and GenerateSequential get the blocks in order, one at a time. they hold the state that passes
    // from one block to the next. GenerateParallel gets the blocks in any order, at the same time on
    // different workers, after the GenerateSequential of the same block. Stop comes in the
    // GenerateSequential of the last block, the GenerateParallel of the blocks before can come after it.
    // Read and the generate calls can run at the same time for different blocks, so they share no state
    struct SignalGenerator {
        enum class WorkType { cpu, io };

        virtual ~SignalGenerator() = default;

        virtual WorkType GetWorkType() = 0;
        // the rate of the output the event plays on
        virtual void SetSampleRate(double sampleRate_) = 0;
        // the rate of the samples Read and the generate calls give, valid after Init
        virtual double GetSampleRate() = 0;

        // GenerateParallel gets workerId in [0, nWorkers)
        virtual void Init(std::int32_t nSlots, std::int32_t nWorkers) = 0;
        virtual void Dispose() = 0;
        virtual void Start() = 0;
        virtual void Stop() = 0;

        // io only, fills buf with the next samples
        virtual void Read(std::span<SCGSample> buf) = 0;
        virtual void GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) = 0;
        // buf is the same as in GenerateSequential of the block
        virtual void GenerateParallel(std::int64_t seq, std::int32_t workerId, std::span<SCGSample> buf) = 0;
    };

    inline void FillZero(std::span<SCGSample> buf) {
        std::fill(buf.begin(), buf.end(), SCGSample{ SCGSampleBase(0.0), SCGSampleBase(0.0) });
    }

}
