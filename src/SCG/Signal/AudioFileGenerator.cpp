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
        std::vector<SCGSampleBase> readBuf;

        // used by Generate
        std::vector<SCGSampleBase> signal;

        double fileSampleRate;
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

    double AudioFileGenerator::GetSampleRate() {
        return impl->fileSampleRate;
    }

    void AudioFileGenerator::Init([[maybe_unused]] std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
        impl->fileSampleRate = ReadFileSampleRate(impl->file, fileName);
    }

    void AudioFileGenerator::Dispose() {
        impl->adapter.Close();
        impl->packet = SSG::Packets::SamplePacket<SCGSampleBase>();
        impl->readBuf = std::vector<SCGSampleBase>();
        impl->signal = std::vector<SCGSampleBase>();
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
    }

    void AudioFileGenerator::Stop() {
        impl->adapter.Close();
    }

    void AudioFileGenerator::Read(std::span<SCGSample> buf) {
        impl->readBuf.resize(buf.size());
        std::size_t n = ReadFirstChannel(impl->adapter, impl->packet, std::span(impl->readBuf));
        Common::Assert(n == buf.size(), "a looping file ended");
        for(std::size_t i = 0; i < buf.size(); ++i) {
            buf[i] = SCGSample{ impl->readBuf[i], SCGSampleBase(0.0) };
        }
    }

    void AudioFileGenerator::GenerateSequential([[maybe_unused]] std::int64_t seq, std::span<SCGSample> buf) {
        impl->signal.resize(buf.size());
        for(std::size_t i = 0; i < buf.size(); ++i) {
            impl->signal[i] = buf[i].real();
        }
        FillZero(buf);
        mod->Process(impl->fileSampleRate, impl->signal, buf);
    }

    void AudioFileGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
