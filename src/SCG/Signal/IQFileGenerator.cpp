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

    double IQFileGenerator::GetSampleRate() {
        return impl->fileSampleRate;
    }

    void IQFileGenerator::Init([[maybe_unused]] std::int32_t nSlots, [[maybe_unused]] std::int32_t nWorkers) {
        impl->fileSampleRate = ReadFileSampleRate(impl->file, fileName);
    }

    void IQFileGenerator::Dispose() {
        impl->adapter.Close();
        impl->packet = SSG::Packets::SamplePacket<SCGSample>();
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
    }

    void IQFileGenerator::Stop() {
        impl->adapter.Close();
    }

    void IQFileGenerator::Read(std::span<SCGSample> buf) {
        std::size_t n = ReadFirstChannel(impl->adapter, impl->packet, buf);
        Common::Assert(!loop || n == buf.size(), "a looping file ended");
        // after the end of the file the rest of the event is silence
        FillZero(buf.subspan(n));
    }

    void IQFileGenerator::GenerateSequential([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::span<SCGSample> buf) {
    }

    void IQFileGenerator::GenerateParallel([[maybe_unused]] std::int64_t seq, [[maybe_unused]] std::int32_t workerId, [[maybe_unused]] std::span<SCGSample> buf) {
    }

}
