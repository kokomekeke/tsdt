#include <vector>
#include "Common/Assert.hpp"
#include "SSG/IO/PlaybackAdapter.hpp"
#include "SSG/IO/RealFileIn.hpp"
#include "SignalFile.hpp"
#include "AudioFileGenerator.hpp"

namespace Sagax::SCG {

    struct AudioFileGenerator::Impl {
        // used by Read
        SSG::IO::RealFileIn<SCGSampleBase> file;
        SSG::IO::PlaybackAdapter<SCGSampleBase> adapter;
        SSG::Packets::SamplePacket<SCGSampleBase> packet;

        // used by GenerateSequential, resample only
        std::vector<SCGSample> modulated;

        double fileSampleRate;
        FileResampler resampler;
        // the samples of the file for each block
        std::vector<std::vector<SCGSampleBase>> slots;
    };

    AudioFileGenerator::AudioFileGenerator() : impl(std::make_unique<Impl>()) {
    }

    AudioFileGenerator::~AudioFileGenerator() = default;

    AudioFileGenerator::WorkType AudioFileGenerator::GetWorkType() {
        return WorkType::io;
    }

    void AudioFileGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    void AudioFileGenerator::Init(std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
        impl->fileSampleRate = ReadFileSampleRate(impl->file, fileName);
        impl->resampler.Init(impl->fileSampleRate, sampleRate);
        impl->slots = std::vector<std::vector<SCGSampleBase>>(std::size_t(nSlots));
    }

    void AudioFileGenerator::Dispose() {
        impl->adapter.Close();
        impl->packet = SSG::Packets::SamplePacket<SCGSampleBase>();
        impl->modulated = std::vector<SCGSample>();
        impl->resampler.Dispose();
        impl->slots = std::vector<std::vector<SCGSampleBase>>();
    }

    void AudioFileGenerator::Start() {
        impl->adapter.file = &impl->file;
        impl->adapter.doLog = false;
        impl->adapter.mode = SSG::IO::FilePlaybackMode::Infinite{};
        impl->adapter.Close();
        impl->file.SetFile(fileName);
        impl->adapter.Reset();
        impl->adapter.ResetSeek();
        impl->adapter.Open();
        mod->Reset();
        impl->resampler.Start();
    }

    void AudioFileGenerator::Stop() {
        impl->adapter.Close();
    }

    void AudioFileGenerator::Read(std::int64_t seq, std::span<SCGSample> buf) {
        auto &slot = impl->slots[std::size_t(seq) % impl->slots.size()];
        slot.resize(impl->resampler.CountInput(buf.size()));
        std::size_t n = ReadFirstChannel(impl->adapter, impl->packet, std::span(slot));
        Common::Assert(n == slot.size(), "a looping file ended");
    }

    // the modulation runs at the rate of the file
    void AudioFileGenerator::GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) {
        auto &slot = impl->slots[std::size_t(seq) % impl->slots.size()];
        if(!impl->resampler.resample) {
            FillZero(buf);
            mod->Process(impl->fileSampleRate, slot, buf);
            return;
        }
        impl->modulated.resize(slot.size());
        FillZero(impl->modulated);
        mod->Process(impl->fileSampleRate, slot, impl->modulated);
        impl->resampler.Process(impl->modulated, buf);
    }

    void AudioFileGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
