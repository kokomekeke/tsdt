#include <vector>
#include "Common/Assert.hpp"
#include "SSG/IO/IQFileIn.hpp"
#include "SSG/IO/PlaybackAdapter.hpp"
#include "SignalFile.hpp"
#include "IQFileGenerator.hpp"

namespace Sagax::SCG {

    struct IQFileGenerator::Impl {
        SSG::IO::IQFileIn<SCGSampleBase> file;
        SSG::IO::PlaybackAdapter<SCGSample> adapter;
        SSG::Packets::SamplePacket<SCGSample> packet;
        double fileSampleRate;
        FileResampler resampler;
        // the samples of the file for each block, resample only
        std::vector<std::vector<SCGSample>> slots;
    };

    IQFileGenerator::IQFileGenerator() : impl(std::make_unique<Impl>()) {
    }

    IQFileGenerator::~IQFileGenerator() = default;

    IQFileGenerator::WorkType IQFileGenerator::GetWorkType() {
        return WorkType::io;
    }

    void IQFileGenerator::SetSampleRate(double sampleRate_) {
        sampleRate = sampleRate_;
    }

    void IQFileGenerator::Init(std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
        impl->fileSampleRate = ReadFileSampleRate(impl->file, fileName);
        impl->resampler.Init(impl->fileSampleRate, sampleRate);
        impl->slots = std::vector<std::vector<SCGSample>>(std::size_t(nSlots));
    }

    void IQFileGenerator::Dispose() {
        impl->adapter.Close();
        impl->packet = SSG::Packets::SamplePacket<SCGSample>();
        impl->resampler.Dispose();
        impl->slots = std::vector<std::vector<SCGSample>>();
    }

    void IQFileGenerator::Start() {
        impl->adapter.file = &impl->file;
        impl->adapter.doLog = false;
        if(loop) {
            impl->adapter.mode = SSG::IO::FilePlaybackMode::Infinite{};
        }
        else {
            impl->adapter.mode = SSG::IO::FilePlaybackMode::File{};
        }
        impl->adapter.Close();
        impl->file.SetFile(fileName);
        impl->adapter.Reset();
        impl->adapter.ResetSeek();
        impl->adapter.Open();
        impl->resampler.Start();
    }

    void IQFileGenerator::Stop() {
        impl->adapter.Close();
    }

    void IQFileGenerator::Read(std::int64_t seq, std::span<SCGSample> buf) {
        std::span<SCGSample> in = buf;
        if(impl->resampler.resample) {
            auto &slot = impl->slots[std::size_t(seq) % impl->slots.size()];
            slot.resize(impl->resampler.CountInput(buf.size()));
            in = slot;
        }
        std::size_t n = ReadFirstChannel(impl->adapter, impl->packet, in);
        Common::Assert(!loop || n == in.size(), "a looping file ended");
        // after the end of the file the rest of the event is silence
        FillZero(in.subspan(n));
    }

    void IQFileGenerator::GenerateSequential(std::int64_t seq, std::span<SCGSample> buf) {
        if(impl->resampler.resample) {
            impl->resampler.Process(impl->slots[std::size_t(seq) % impl->slots.size()], buf);
        }
    }

    void IQFileGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
