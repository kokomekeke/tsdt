#pragma once
#include <algorithm>
#include <format>
#include <span>
#include <string>
#include "Common/Assert.hpp"
#include "SSG/IO/PlaybackAdapter.hpp"
#include "SSG/IO/SampleFile.hpp"

namespace Sagax::SCG {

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
