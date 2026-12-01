#pragma once
#include <algorithm>
#include <cstdint>
#include <format>
#include <memory>
#include <span>
#include <string>
#include <vector>
#include "Common/Assert.hpp"
#include "SSG/IO/PlaybackAdapter.hpp"
#include "SSG/IO/SampleFile.hpp"
#include "SSG/Resampler/Resampler.hpp"
#include "SCG/Scenario/Sample.hpp"

namespace Sagax::SCG {

    // brings the samples of a file to the rate of the output, in exact counts. CountInput gives how many
    // samples of the file to read for the next nOut samples of the output, Process makes the samples of
    // the output from them. each gets the blocks of an event in order, CountInput in Read and Process in
    // GenerateSequential.
    // the resampler starts with warmup zeros in its filters. after that its output differs from
    // inputs * ratio by at most bound samples, ratio = num / den. the reads are lead samples ahead of
    // the ratio, so lead * ratio >= bound and the resampler always has enough. what it made past the
    // block waits in queue
    struct FileResampler {
        bool resample;
        std::uint64_t num;
        std::uint64_t den;
        std::size_t warmup;
        std::uint64_t lead;

        // used by CountInput, nOut * den = q * num + r with r < num
        std::uint64_t q;
        std::uint64_t r;
        std::uint64_t nInTotal;

        // used by Process
        std::unique_ptr<SSG::Resampler::Resampler<SCGSample>> resampler;
        std::vector<SCGSample> queue;

        void Init(double fileSampleRate, double outputSampleRate);
        void Dispose();
        void Start();
        std::size_t CountInput(std::size_t nOut);
        // resample only
        void Process(std::span<const SCGSample> in, std::span<SCGSample> out);
    };

    // reads the sample rate of the file and checks that it can be played
    template<typename T>
    double ReadFileSampleRate(SSG::IO::SampleFileIn<T> &file, const std::string &fileName) {
        file.SetFile(fileName);
        file.Open();
        Common::Assert(file.IsOpen(), std::format("failed to open file: {}", fileName));
        SSG::IO::SampleFileMeta meta = file.GetMeta();
        file.Close();
        Common::Assert(meta.sampleRate.has_value(), std::format("file has no samplerate info: {}", fileName));
        Common::Assert(meta.nSamples.has_value() && meta.nSamples.value() > 0, std::format("file has no samples or missing samplecount info: {}", fileName));
        return meta.sampleRate.value();
    }

    // fills out from the first channel of the file. returns how many samples were read, which is
    // fewer than asked for only when the mode ends the playback
    template<typename T>
    std::size_t ReadFirstChannel(SSG::IO::PlaybackAdapter<T> &adapter, SSG::Packets::SamplePacket<T> &packet, std::span<T> out) {
        std::size_t n = 0;
        while(n < out.size()) {
            adapter.nSamples = out.size() - n;
            auto plan = adapter.GetReadPlan();
            if(!plan.doRead) {
                break;
            }
            adapter.CommitReadPlan(plan, packet);
            // the channels of a packet follow each other, the first one is at the front
            std::copy_n(packet.data.begin(), packet.nSamples, out.begin() + std::ptrdiff_t(n));
            n += packet.nSamples;
        }
        return n;
    }

}
