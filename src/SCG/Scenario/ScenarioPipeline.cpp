#include <algorithm>
#include <chrono>
#include <cmath>
#include <complex>
#include <format>
#include <numbers>
#include <optional>
#include <span>
#include <thread>
#include "Common/Assert.hpp"
#include "Pipeline3/PipelinePlan.hpp"
#include "SSG/IO/IQFileOut.hpp"
#include "SSG/Math/Math.hpp"
#include "SCG/Signal/IQFileGenerator.hpp"
#include "ScenarioPipeline.hpp"

namespace Sagax::SCG {

    using Pipeline3::TaskContext;
    using Pipeline3::ExecutionParams;

    namespace {

        const SCGSample zero{ SCGSampleBase(0.0), SCGSampleBase(0.0) };

        // the part of one event in a block, the rest of the block is silence on the line
        struct Segment {
            std::int32_t iEvent; // index into ScenarioLayout::events
            std::int64_t iStart; // in samples of the output
            std::size_t count;
            std::size_t offset; // in LinePacket::samples
            bool first; // the first samples of the event
            bool last; // the last samples of the event
        };

        struct LinePacket {
            std::vector<Segment> segments;
            std::vector<SCGSample> samples;
        };

        // the samples [iSample, iSample + nSamples) of every channel
        struct OutputBlock {
            std::int64_t iSample;
            std::size_t nSamples;
            std::vector<SCGSample> data;
            std::vector<std::span<const SCGSample>> channels;
        };

        struct Packet {
            std::vector<LinePacket> lines;
            std::vector<OutputBlock> outputs;
        };

        struct EventState {
            bool initialized = false;
            bool started = false;
        };

        struct OutputClock {
            std::uint64_t rate; // in millihertz
            std::uint64_t remainder;
            std::int64_t iSample;
        };

        // used by Tune
        struct LineState {
            double phase;
            double omega;
            std::vector<SCGSample> tone;
        };

        struct OutputState {
            // used by Sink. authorized is written by Authorize under the mutex of the sink stage
            bool transmitting;
            bool authorized;
            std::vector<std::size_t> eventsByEnd; // into ScenarioLayout::events, ordered by iEnd
            std::size_t iNextStart; // into ScenarioLayout::Output::events
            std::size_t iNextEnd; // into eventsByEnd
            std::vector<std::unique_ptr<SSG::IO::IQFileOut<SCGSampleBase>>> recordFiles;
            SSG::Packets::SamplePacket<SCGSample> channelPacket;

            // used by ReadPlayback, one per channel
            std::vector<std::unique_ptr<IQFileGenerator>> recordings;
        };

        // a timed device gets its first block this long before the start time
        constexpr std::chrono::seconds handOverLead(1);

        std::uint64_t ToMillihertz(double sampleRate) {
            Common::Assert(sampleRate > 0.0, "sample rate has to be positive");
            return std::uint64_t(std::llround(sampleRate * 1000.0));
        }
    }

    void AddLines(ScenarioLayout &layout) {
        for(std::size_t ie = 0; ie < layout.events.size(); ++ie) {
            auto &e = layout.events[ie];
            auto &output = layout.outputs[e.iOutput];
            SignalGenerator::WorkType workType = e.generator->GetWorkType();
            auto it = std::find_if(output.lines.begin(), output.lines.end(), [&](std::size_t il) {
                auto &line = layout.lines[il];
                return line.iChannel == e.iChannel
                    && line.workType == workType
                    && layout.events[line.events.back()].iEnd <= e.iStart;
            });
            if(it == output.lines.end()) {
                output.lines.push_back(layout.lines.size());
                layout.lines.push_back(ScenarioLayout::Line{ e.iOutput, e.iChannel, workType, { } });
                it = output.lines.end() - 1;
            }
            layout.lines[*it].events.push_back(ie);
        }
    }

    std::int32_t GetDefaultCpuThreadCount() {
        return std::max(std::int32_t(1), std::int32_t(std::thread::hardware_concurrency()));
    }

    struct ScenarioPipeline::Impl {
        ScenarioLayout layout;
        std::vector<EventState> eventStates;

        std::vector<Packet> packets;
        std::int32_t nPackets = 0;
        std::int32_t nCpuThreads = 0;

        // used by Clock
        std::uint64_t maxRate;
        std::vector<OutputClock> outputClocks;
        std::vector<std::size_t> lineNext; // into ScenarioLayout::Line::events

        std::vector<std::unique_ptr<LineState>> lineStates;
        std::vector<std::unique_ptr<OutputState>> outputStates;

        // the sink stage of every output, stream and playback mode
        std::vector<std::int32_t> sinkStages;

        bool isSetup = false;
        // destroyed before the members above, which its stages use
        Pipeline3::PipelineEngine engine;

        ~Impl() {
            if(isSetup) {
                engine.Stop(false);
                engine.Join();
            }
        }

        Packet &PacketOf(const TaskContext &ctx) {
            return packets[std::size_t(ctx.seq) % packets.size()];
        }

        SignalGenerator &GeneratorOf(std::int32_t iEvent) {
            return *layout.events[std::size_t(iEvent)].generator;
        }

        bool AllOutputsDone() {
            for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                if(outputClocks[io].iSample < layout.outputs[io].nSamples) {
                    return false;
                }
            }
            return true;
        }


        // init

        void InitState() {
            maxRate = 0;
            outputClocks.assign(layout.outputs.size(), OutputClock{});
            for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                outputClocks[io].rate = ToMillihertz(layout.outputs[io].sampleRate);
                maxRate = std::max(maxRate, outputClocks[io].rate);
            }
            lineNext.assign(layout.lines.size(), 0);

            lineStates.clear();
            for(std::size_t il = 0; il < layout.lines.size(); ++il) {
                auto s = std::make_unique<LineState>();
                s->phase = 0.0;
                s->omega = 0.0;
                lineStates.push_back(std::move(s));
            }
            outputStates.clear();
            for(auto &output : layout.outputs) {
                auto s = std::make_unique<OutputState>();
                s->transmitting = false;
                s->authorized = false;
                s->eventsByEnd = output.events;
                std::stable_sort(s->eventsByEnd.begin(), s->eventsByEnd.end(), [&](std::size_t e1, std::size_t e2) {
                    return layout.events[e1].iEnd < layout.events[e2].iEnd;
                });
                s->iNextStart = 0;
                s->iNextEnd = 0;
                outputStates.push_back(std::move(s));
            }
        }

        void InitEvents() {
            eventStates = std::vector<EventState>(layout.events.size());
            if(layout.mode == ScenarioLayout::Mode::playback) {
                for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                    for(auto &file : layout.outputs[io].files) {
                        auto gen = std::make_unique<IQFileGenerator>();
                        gen->fileName = file;
                        gen->loop = false;
                        gen->SetSampleRate(layout.outputs[io].sampleRate);
                        gen->Init(nPackets, nCpuThreads);
                        outputStates[io]->recordings.push_back(std::move(gen));
                    }
                }
                return;
            }
            for(std::size_t ie = 0; ie < layout.events.size(); ++ie) {
                layout.events[ie].generator->Init(nPackets, nCpuThreads);
                eventStates[ie].initialized = true;
            }
        }

        // the largest block of each output
        void InitPackets() {
            std::vector<std::size_t> maxBlock(layout.outputs.size());
            for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                maxBlock[io] = std::size_t((scgBlockSize * outputClocks[io].rate + maxRate - 1) / maxRate);
            }

            packets = std::vector<Packet>(std::size_t(nPackets));
            for(auto &p : packets) {
                p.lines.resize(layout.lines.size());
                for(std::size_t il = 0; il < layout.lines.size(); ++il) {
                    p.lines[il].samples.reserve(maxBlock[layout.lines[il].iOutput]);
                }
                p.outputs.resize(layout.outputs.size());
                for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                    std::size_t nChannels = layout.outputs[io].nChannels;
                    p.outputs[io].data.reserve(nChannels * maxBlock[io]);
                    p.outputs[io].channels.reserve(nChannels);
                }
            }
        }

        void StopGenerators() {
            for(std::size_t ie = 0; ie < eventStates.size(); ++ie) {
                if(eventStates[ie].started) {
                    layout.events[ie].generator->Stop();
                    eventStates[ie].started = false;
                }
            }
        }

        void DisposeGenerators() {
            StopGenerators();
            for(std::size_t ie = 0; ie < eventStates.size(); ++ie) {
                if(eventStates[ie].initialized) {
                    layout.events[ie].generator->Dispose();
                    eventStates[ie].initialized = false;
                }
            }
            for(auto &os : outputStates) {
                for(auto &gen : os->recordings) {
                    gen->Dispose();
                }
                os->recordings.clear();
            }
        }


        // start and stop of the engine

        void OnStart() {
            if(layout.mode != ScenarioLayout::Mode::record) {
                Common::Assert(layout.callbacks.startTime.has_value(), "streaming needs a start time");
            }
            for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                auto &output = layout.outputs[io];
                auto &os = *outputStates[io];
                switch(layout.mode) {
                    case ScenarioLayout::Mode::stream: {
                        output.device->Start();
                    } break;
                    case ScenarioLayout::Mode::record: {
                        os.recordFiles.clear();
                        for(std::size_t ic = 0; ic < output.nChannels; ++ic) {
                            auto file = std::make_unique<SSG::IO::IQFileOut<SCGSampleBase>>();
                            os.channelPacket.Reshape(output.sampleRate, 1, 0, true);
                            os.channelPacket.meta.AddEntry<SSG::Packets::MFrequency>().frequency = output.centers[ic];
                            file->Open(output.files[ic], os.channelPacket);
                            os.channelPacket.meta.Clear();
                            Common::Assert(file->IsOpen(), std::format("failed to open file: {}", output.files[ic]));
                            os.recordFiles.push_back(std::move(file));
                        }
                    } break;
                    case ScenarioLayout::Mode::playback: {
                        for(auto &gen : os.recordings) {
                            gen->Start();
                        }
                        output.device->Start();
                    } break;
                }
            }
        }

        void OnStop() {
            for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                auto &output = layout.outputs[io];
                auto &os = *outputStates[io];
                for(auto &file : os.recordFiles) {
                    if(file->IsOpen()) {
                        file->Close();
                    }
                }
                os.recordFiles.clear();
                for(auto &gen : os.recordings) {
                    gen->Stop();
                }
                if(output.device) {
                    output.device->Stop();
                }
            }
        }


        // stages

        // gives the next block of every output and the segments of the lines. every other
        // stage depends on this
        void Clock(TaskContext &ctx) {
            if(AllOutputsDone()) {
                ctx.drop = true;
                ctx.stop = true;
                return;
            }
            Packet &p = PacketOf(ctx);
            for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                auto &output = layout.outputs[io];
                auto &oc = outputClocks[io];
                auto &ob = p.outputs[io];

                // the passes are scgBlockSize samples of the fastest output, the others get the part of
                // that time that their rates give
                oc.remainder += scgBlockSize * oc.rate;
                std::uint64_t n = oc.remainder / maxRate;
                oc.remainder -= n * maxRate;
                n = std::min(n, std::uint64_t(output.nSamples - oc.iSample));

                ob.iSample = oc.iSample;
                ob.nSamples = std::size_t(n);
                oc.iSample += std::int64_t(n);
            }
            for(std::size_t il = 0; il < layout.lines.size(); ++il) {
                ClockLine(il, p.outputs[layout.lines[il].iOutput], p.lines[il]);
            }
        }

        void ClockLine(std::size_t il, const OutputBlock &ob, LinePacket &lp) {
            auto &line = layout.lines[il];
            std::size_t &iNext = lineNext[il];
            std::int64_t iEnd = ob.iSample + std::int64_t(ob.nSamples);
            lp.segments.clear();
            std::size_t offset = 0;
            while(iNext < line.events.size()) {
                std::size_t ie = line.events[iNext];
                auto &e = layout.events[ie];
                if(e.iStart >= iEnd) {
                    break;
                }
                std::int64_t i = std::max(ob.iSample, e.iStart);
                std::int64_t next = std::min(iEnd, e.iEnd);
                std::size_t count = std::size_t(next - i);
                lp.segments.push_back(Segment{ std::int32_t(ie), i, count, offset, i == e.iStart, next == e.iEnd });
                offset += count;
                if(next < e.iEnd) {
                    break;
                }
                ++iNext;
            }
            lp.samples.resize(offset);
        }

        // io lines only
        void Read(TaskContext &ctx, std::size_t il) {
            LinePacket &lp = PacketOf(ctx).lines[il];
            for(auto &s : lp.segments) {
                SignalGenerator &gen = GeneratorOf(s.iEvent);
                if(s.first) {
                    gen.Start();
                    eventStates[std::size_t(s.iEvent)].started = true;
                }
                gen.Read(ctx.seq, std::span(lp.samples).subspan(s.offset, s.count));
            }
        }

        void GenerateSequential(TaskContext &ctx, std::size_t il) {
            LinePacket &lp = PacketOf(ctx).lines[il];
            bool startHere = layout.lines[il].workType == SignalGenerator::WorkType::cpu;
            for(auto &s : lp.segments) {
                SignalGenerator &gen = GeneratorOf(s.iEvent);
                if(startHere && s.first) {
                    gen.Start();
                    eventStates[std::size_t(s.iEvent)].started = true;
                }
                gen.GenerateSequential(ctx.seq, std::span(lp.samples).subspan(s.offset, s.count));
                if(s.last) {
                    gen.Stop();
                    eventStates[std::size_t(s.iEvent)].started = false;
                }
            }
        }

        void GenerateParallel(TaskContext &ctx, std::size_t il) {
            LinePacket &lp = PacketOf(ctx).lines[il];
            for(auto &s : lp.segments) {
                GeneratorOf(s.iEvent).GenerateParallel(ctx.seq, ctx.workerId, std::span(lp.samples).subspan(s.offset, s.count));
            }
        }

        // moves the events to their frequencies and amplitudes, the phase of the line is continuous
        void Tune(TaskContext &ctx, std::size_t il) {
            LinePacket &lp = PacketOf(ctx).lines[il];
            LineState &ls = *lineStates[il];
            auto &line = layout.lines[il];
            auto &output = layout.outputs[line.iOutput];
            for(auto &s : lp.segments) {
                auto &e = layout.events[std::size_t(s.iEvent)];
                double freqTune = e.frequency - output.centers[line.iChannel];
                double omega = 2.0 * std::numbers::pi * (freqTune / output.sampleRate);
                if(omega != ls.omega) {
                    ls.tone.clear();
                    ls.omega = omega;
                }
                if(ls.tone.size() < s.count) {
                    std::size_t n = ls.tone.size();
                    ls.tone.resize(s.count);
                    for(std::size_t i = n; i < s.count; ++i) {
                        ls.tone[i] = SCGSample(std::polar(1.0, double(i) * omega));
                    }
                }
                auto out = std::span(lp.samples).subspan(s.offset, s.count);
                SCGSample p = SCGSample(std::polar(e.amplitude, ls.phase));
                ls.phase = std::fmod(ls.phase + omega * double(s.count), 2.0 * std::numbers::pi);
                SSG::Math::MulV<SCGSample>(out, std::span(ls.tone.begin(), ls.tone.begin() + std::ptrdiff_t(s.count)));
                SSG::Math::MulC<SCGSample>(out, p);
            }
        }

        void Merge(TaskContext &ctx, std::size_t io) {
            Packet &p = PacketOf(ctx);
            OutputBlock &ob = p.outputs[io];
            auto &output = layout.outputs[io];
            std::size_t n = ob.nSamples;
            ob.data.assign(output.nChannels * n, zero);
            ob.channels.clear();
            for(std::size_t ic = 0; ic < output.nChannels; ++ic) {
                ob.channels.push_back(std::span(ob.data).subspan(ic * n, n));
            }
            for(std::size_t il : output.lines) {
                LinePacket &lp = p.lines[il];
                std::size_t ic = layout.lines[il].iChannel;
                for(auto &s : lp.segments) {
                    auto sum = std::span(ob.data).subspan(ic * n + std::size_t(s.iStart - ob.iSample), s.count);
                    auto samples = std::span(lp.samples).subspan(s.offset, s.count);
                    for(std::size_t i = 0; i < s.count; ++i) {
                        sum[i] += samples[i];
                    }
                }
            }
        }

        // playback mode, reads the recording of every channel at the rate of the output
        void ReadPlayback(TaskContext &ctx, std::size_t io) {
            OutputBlock &ob = PacketOf(ctx).outputs[io];
            auto &output = layout.outputs[io];
            auto &os = *outputStates[io];
            std::size_t n = ob.nSamples;
            ob.data.resize(output.nChannels * n);
            ob.channels.clear();
            for(std::size_t ic = 0; ic < output.nChannels; ++ic) {
                auto out = std::span(ob.data).subspan(ic * n, n);
                if(n > 0) {
                    os.recordings[ic]->Read(ctx.seq, out);
                    os.recordings[ic]->GenerateSequential(ctx.seq, out);
                    os.recordings[ic]->GenerateParallel(ctx.seq, 0, out);
                }
                ob.channels.push_back(out);
            }
        }

        void SinkRecord(TaskContext &ctx, std::size_t io) {
            OutputBlock &ob = PacketOf(ctx).outputs[io];
            auto &output = layout.outputs[io];
            auto &os = *outputStates[io];
            if(ob.nSamples == 0) {
                return;
            }
            for(std::size_t ic = 0; ic < output.nChannels; ++ic) {
                os.channelPacket.Reshape(output.sampleRate, 1, ob.nSamples, false);
                std::copy(ob.channels[ic].begin(), ob.channels[ic].end(), os.channelPacket.data.begin());
                os.recordFiles[ic]->WritePacket(os.channelPacket);
            }
        }

        // the first block waits until the pipeline is authorized and handOverLead before the start time,
        // and is passed with the start time, the device holds the samples until then. a stop without
        // flush interrupts the wait, and the call is repeated if the engine is started again.
        // the event callbacks are called when the samples of the event are handed to the device,
        // with the time the device transmits them at. after the last block the device sends what
        // it holds
        void SinkStream(TaskContext &ctx, std::size_t io) {
            OutputBlock &ob = PacketOf(ctx).outputs[io];
            auto &output = layout.outputs[io];
            auto &os = *outputStates[io];
            auto startTime = layout.callbacks.startTime.value();
            if(ob.nSamples == 0) {
                return;
            }
            std::optional<std::chrono::system_clock::time_point> blockTime;
            if(!os.transmitting) {
                auto handOver = startTime - handOverLead;
                while(!ctx.stopRequested && !(os.authorized && std::chrono::system_clock::now() >= handOver)) {
                    if(os.authorized) {
                        ctx.cv->wait_until(*ctx.lck, handOver);
                    }
                    else {
                        ctx.cv->wait(*ctx.lck);
                    }
                }
                if(ctx.stopRequested) {
                    ctx.interrupted = true;
                    return;
                }
                blockTime = startTime;
                os.transmitting = true;
            }

            auto timeOf = [&](std::int64_t iSample) {
                return startTime + std::chrono::duration_cast<std::chrono::system_clock::duration>(
                    std::chrono::duration<double>(double(iSample) / output.sampleRate)
                );
            };

            std::int64_t iEnd = ob.iSample + std::int64_t(ob.nSamples);
            while(os.iNextStart < output.events.size() && layout.events[output.events[os.iNextStart]].iStart < iEnd) {
                auto &e = layout.events[output.events[os.iNextStart]];
                if(layout.callbacks.eventStart) {
                    layout.callbacks.eventStart(std::int32_t(output.events[os.iNextStart]), timeOf(e.iStart));
                }
                ++os.iNextStart;
            }
            output.device->Take(ob.channels, blockTime);
            while(os.iNextEnd < os.eventsByEnd.size() && layout.events[os.eventsByEnd[os.iNextEnd]].iEnd <= iEnd) {
                auto &e = layout.events[os.eventsByEnd[os.iNextEnd]];
                if(layout.callbacks.eventEnd) {
                    layout.callbacks.eventEnd(std::int32_t(os.eventsByEnd[os.iNextEnd]), timeOf(e.iEnd));
                }
                ++os.iNextEnd;
            }
            if(iEnd >= output.nSamples) {
                output.device->Flush();
            }
        }


        void BuildPlan(Pipeline3::PipelinePlan &plan) {
            ExecutionParams ioParams{ .io = true, .sequential = true };
            ExecutionParams cpuParams{ .io = false, .sequential = true };
            ExecutionParams parallelParams{ .io = false, .sequential = false };

            std::int32_t clock = Pipeline3::AddStage(plan, cpuParams, {}, [this](TaskContext &ctx) { Clock(ctx); });

            if(layout.mode == ScenarioLayout::Mode::playback) {
                for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                    std::int32_t read = Pipeline3::AddStage(plan, ioParams, { clock }, [this, io](TaskContext &ctx) { ReadPlayback(ctx, io); });
                    sinkStages.push_back(Pipeline3::AddStage(plan, ioParams, { read }, [this, io](TaskContext &ctx) { SinkStream(ctx, io); }));
                }
            }
            else {
                std::vector<std::int32_t> tunes;
                for(std::size_t il = 0; il < layout.lines.size(); ++il) {
                    std::int32_t prev = clock;
                    if(layout.lines[il].workType == SignalGenerator::WorkType::io) {
                        prev = Pipeline3::AddStage(plan, ioParams, { prev }, [this, il](TaskContext &ctx) { Read(ctx, il); });
                    }
                    prev = Pipeline3::AddStage(plan, cpuParams, { prev }, [this, il](TaskContext &ctx) { GenerateSequential(ctx, il); });
                    prev = Pipeline3::AddStage(plan, parallelParams, { prev }, [this, il](TaskContext &ctx) { GenerateParallel(ctx, il); });
                    prev = Pipeline3::AddStage(plan, cpuParams, { prev }, [this, il](TaskContext &ctx) { Tune(ctx, il); });
                    tunes.push_back(prev);
                }
                for(std::size_t io = 0; io < layout.outputs.size(); ++io) {
                    std::vector<std::int32_t> deps = { clock };
                    for(std::size_t il : layout.outputs[io].lines) {
                        deps.push_back(tunes[il]);
                    }
                    std::int32_t merge = Pipeline3::AddStage(plan, cpuParams, deps, [this, io](TaskContext &ctx) { Merge(ctx, io); });
                    if(layout.mode == ScenarioLayout::Mode::record) {
                        Pipeline3::AddStage(plan, ioParams, { merge }, [this, io](TaskContext &ctx) { SinkRecord(ctx, io); });
                    }
                    else {
                        sinkStages.push_back(Pipeline3::AddStage(plan, ioParams, { merge }, [this, io](TaskContext &ctx) { SinkStream(ctx, io); }));
                    }
                }
            }

            plan.startFn = [this]() { OnStart(); };
            plan.stopFn = [this]() { OnStop(); };
        }
    };


    ScenarioPipeline::ScenarioPipeline() : impl(std::make_unique<Impl>()) {
    }

    ScenarioPipeline::~ScenarioPipeline() {
        Dispose();
    }

    ScenarioPipeline::ScenarioPipeline(ScenarioPipeline &&other) = default;

    ScenarioPipeline &ScenarioPipeline::operator=(ScenarioPipeline &&other) = default;

    void ScenarioPipeline::SetLayout(ScenarioLayout &&layout) {
        Common::Assert(!impl->isSetup, "layout set after setup");
        Common::Assert(std::is_sorted(layout.events.begin(), layout.events.end(), [](const ScenarioLayout::Event &e1, const ScenarioLayout::Event &e2) {
            return e1.iStart < e2.iStart;
        }), "the events are not ordered by their start");
        impl->layout = std::move(layout);
    }

    void ScenarioPipeline::SetStartTime(std::chrono::system_clock::time_point startTime) {
        impl->layout.callbacks.startTime = startTime;
    }

    void ScenarioPipeline::Setup(Common::ThreadPool &threadPool, std::int32_t nCpuThreads) {
        Common::Assert(nCpuThreads >= 1, "at least one cpu thread is needed");
        Pipeline3::PipelinePlan plan;
        impl->BuildPlan(plan);
        impl->nPackets = std::max(std::int32_t(16), 2 * nCpuThreads);
        impl->nCpuThreads = nCpuThreads;
        impl->engine.Setup(std::move(plan), threadPool, Pipeline3::PipelineEngine::Params{ nCpuThreads, impl->nPackets });
        impl->isSetup = true;
    }

    void ScenarioPipeline::Init_() {
        Common::Assert(impl->isSetup, "init before setup");
        // Init() marks the resource valid only after Init_ returns, the ones that already came up
        // are taken down before the exception leaves
        try {
            for(auto &p : ownedResources) {
                p->Init();
            }
            for(auto p : resources) {
                p->Init();
            }
            impl->InitState();
            impl->InitEvents();
            impl->InitPackets();
        }
        catch(...) {
            Dispose_();
            throw;
        }
    }

    void ScenarioPipeline::Dispose_() {
        if(!impl) {
            return;
        }
        if(impl->isSetup) {
            impl->engine.Stop(false);
            impl->engine.Join();
            impl->engine.Reset();
        }
        impl->DisposeGenerators();
        impl->packets = std::vector<Packet>();
        for(auto p : resources) {
            p->Dispose();
        }
        for(auto &p : ownedResources) {
            p->Dispose();
        }
    }

    void ScenarioPipeline::Start() {
        Common::Assert(Valid(), "start before init");
        impl->engine.Start();
    }

    void ScenarioPipeline::Authorize() {
        Common::Assert(Valid(), "authorize before init");
        for(std::size_t io = 0; io < impl->sinkStages.size(); ++io) {
            {
                std::lock_guard lck(*impl->engine.GetMutex(impl->sinkStages[io]));
                impl->outputStates[io]->authorized = true;
            }
            impl->engine.Notify(impl->sinkStages[io]);
        }
    }

    void ScenarioPipeline::Stop(bool flush) {
        impl->engine.Stop(flush);
    }

    void ScenarioPipeline::Join() {
        impl->engine.Join();
    }

    Pipeline3::PipelineEngine::RunState ScenarioPipeline::GetState() {
        return impl->engine.GetState();
    }

    std::exception_ptr ScenarioPipeline::GetError() {
        return impl->engine.GetError().error;
    }

}
