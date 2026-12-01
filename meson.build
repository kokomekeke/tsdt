project(
    'scg',
    ['cpp', 'c'],
    default_options: [
        'cpp_std=c++20',
        'c_std=c11',
        'warning_level=3',
    ],
    meson_version: '>=1.1'
)
isWindows = host_machine.system() in [ 'windows' ]
fs = import('fs')


compiler = meson.get_compiler('cpp')
if compiler.get_id() == 'gcc'
    message('Compiler: GCC')
    # Ubuntu 24.04 with libuhd-dev dependency failed becouse of linking error.
    # It was necessary to delete the static link flag from meson.
    cpp_args = []
    link_args = []
    # This was the original linking strategy for gcc and std. If it's not working for you restore it.
    # cpp_args = ['-static-libgcc', '-static-libstdc++']
    # link_args = ['-static-libgcc', '-static-libstdc++']

    # non-oneapi resampler implementation is slow without these. a debug build stays
    # unoptimized
    if get_option('buildtype') != 'debug'
        add_project_arguments(
            ['-O3', '-march=native', '-ffast-math'],
            language: 'cpp'
        )
    endif

elif compiler.get_id() == 'clang'
    message('Compiler: LLVM/clang')
    cpp_args = ['-stdlib=libc++']
    link_args = []

    # non-oneapi resampler implementation is slow without these
    # add_project_arguments(
    #     ['-O3', '-march=native', '-ffast-math'],
    #     language: 'cpp'
    # )

elif compiler.get_id() == 'msvc'
    message('Compiler: MSVC')
    # asio prints a message when _WIN32_WINNT is not set, 0x0601 is the one it assumes
    cpp_args = [
        '/DNOMINMAX',
        '/D_WIN32_WINNT=0x0601',
    ]
    link_args = []
endif


buildScg = get_option('build_scg')
buildScgServer = get_option('build_scgserver')
buildScgLint = get_option('build_scg_lint')
buildScgBench = get_option('build_scg_bench')


ssgSub = subproject('SSG', default_options: ['build_tests=false'])
commonLibDep = ssgSub.get_variable('commonLibDep')
jsonLibDep = ssgSub.get_variable('jsonLibDep')
coreLibDep = ssgSub.get_variable('coreLibDep')
pipeline3LibDep = ssgSub.get_variable('pipeline3LibDep')
ssgLibDep = ssgSub.get_variable('ssgLibDep')
ssg_defines = ssgSub.get_variable('ssg_defines')

scg_defines = []

# the gnss engine. without it a spoofer that is not mocked is refused by ValidateRid
if get_option('have_ssp')
    sspSub = subproject('SSP')
    sspDeps = [ sspSub.get_variable('sspDep') ]
    scg_defines += ['-DHAVE_SSP']
else
    sspDeps = []
    message('building without the ssp gnss engine')
endif

# UHDDlls holds the uhd and libusb dlls as [ source, name ] pairs, only defined when ssg
# is built with usrp. the copies land next to the executables
foreach t : ssgSub.get_variable('UHDDlls', [])
    fs.copyfile(t[0], t[1])
endforeach

# beast is header only, this carries the include directory and the socket libraries
# the boost subproject sits inside ssg and resolves by name once ssg is configured
if isWindows
    beastDeps = [
        subproject('Boost').get_variable('BoostHeaderDep'),
        compiler.find_library('ws2_32'),
        compiler.find_library('mswsock'),
    ]
else
    beastDeps = [ dependency('boost') ]
endif

# https in Fetch runs on openssl. on windows it comes from vcpkg like mosquitto, and its dlls
# are copied next to the executables. a debug build takes them from debug/bin, a release
# build from bin
beastDeps += [ dependency('openssl') ]
if isWindows
    vcpkgRoots = get_option('cmake_prefix_path')
    assert(vcpkgRoots.length() == 1, 'cmake_prefix_path has to name the vcpkg_installed/x64-windows directory alone')
    isDebugBuild = get_option('buildtype') == 'debug'
    vcpkgBin = vcpkgRoots[0] / (isDebugBuild ? 'debug/bin' : 'bin')
    foreach name : [ 'libssl-3-x64.dll', 'libcrypto-3-x64.dll' ]
        fs.copyfile(vcpkgBin / name, name)
    endforeach
endif


scgLib = static_library(
    'scg_core',
    sources: [
        'src/SCG/Json/Scenario.cpp',
        'src/SCG/Json/Rid.cpp',
        'src/SCG/Json/ServerConfig.cpp',
        'src/SCG/Json/Tsd.cpp',
        # 'src/SCG/Output/OutputDevice.cpp',
        'src/SCG/Output/FileOutputDevice.cpp',
        'src/SCG/Output/MockOutputDevice.cpp',
        'src/SCG/Output/UsrpB200Device.cpp',
        'src/SCG/Output/SidekiqDevice.cpp',
        'src/SCG/Output/OutputTransform.cpp',
        'src/SCG/Scenario/BuildPipeline.cpp',
        'src/SCG/Scenario/OutputVariant.cpp',
        'src/SCG/Scenario/ScenarioPipeline.cpp',
        'src/SCG/Scenario/Validate.cpp',
        'src/SCG/Signal/Gnss.cpp',
        'src/SCG/Signal/AudioFileGenerator.cpp',
        'src/SCG/Signal/ChirpGenerator.cpp',
        'src/SCG/Signal/GnssSpoofingGenerator.cpp',
        'src/SCG/Signal/IQFileGenerator.cpp',
        'src/SCG/Signal/NoiseGenerator.cpp',
        'src/SCG/Signal/PulseGenerator.cpp',
        'src/SCG/Signal/ToneGenerator.cpp',
        'src/SCG/Signal/ZeroGenerator.cpp',
        'src/SCG/Signal/SignalFile.cpp',
        'src/SCG/Signal/SignalTransform.cpp',
        'src/SCG/Sisi/GnssRecording.cpp',
        'src/SCG/Sisi/TsdTransform.cpp',
        'src/SCG/Utility/Fetch.cpp',
        'src/SCG/Utility/NoiseBuffer.cpp',
        'src/SCG/Utility/SignalHandler.cpp',
        'src/SCG/Utility/TimeFormat.cpp',
        'src/SCG/Utility/Uuid.cpp',
        'src/SCG/Utility/WaitUntil.cpp',
    ],
    include_directories: [ 'src/' ],
    dependencies: [
        commonLibDep,
        jsonLibDep,
        coreLibDep,
        pipeline3LibDep,
        ssgLibDep,
        sspDeps,
        beastDeps
    ],
    cpp_args: cpp_args + ssg_defines + scg_defines,
    link_args: link_args,
)
scgLibDep = declare_dependency(
    link_with: scgLib,
    include_directories: [],
    dependencies: beastDeps
)


if buildScg
    executable(
        'scg',
        sources: [
            'src/SCG/Cli/main_scg.cpp',
            'src/SCG/Cli/Program.cpp',
        ],
        include_directories: [ 'src/' ],
        dependencies: [
            commonLibDep,
            jsonLibDep,
            coreLibDep,
            pipeline3LibDep,
            ssgLibDep,
            scgLibDep
        ],
        cpp_args: cpp_args + ssg_defines + scg_defines,
        link_args: link_args,
    )
endif

if buildScgLint
    executable(
        'scglint',
        sources: [
            'src/SCG/Lint/main_scglint.cpp',
            'src/SCG/Lint/Program.cpp',
        ],
        include_directories: [ 'src/' ],
        dependencies: [
            commonLibDep,
            jsonLibDep,
            coreLibDep,
            pipeline3LibDep,
            ssgLibDep,
            scgLibDep
        ],
        cpp_args: cpp_args + ssg_defines + scg_defines,
        link_args: link_args,
    )
endif

if buildScgBench
    executable(
        'scgbench',
        sources: [
            'src/SCG/Bench/main_scgbench.cpp',
        ],
        include_directories: [ 'src/' ],
        dependencies: [
            commonLibDep,
            jsonLibDep,
            coreLibDep,
            pipeline3LibDep,
            ssgLibDep,
            scgLibDep
        ],
        cpp_args: cpp_args + ssg_defines + scg_defines,
        link_args: link_args,
    )
endif

if buildScgServer
    if isWindows
        mosquittoDep = dependency('mosquitto')

        # the dlls mosquitto loads come from vcpkg and are copied next to the executables.
        # a debug build links the debug libraries, their dlls are in debug/bin and carry their
        # own names. the openssl ones are copied above
        vcpkgDlls = [
            'mosquitto.dll',
            isDebugBuild ? 'pthreadVC3d.dll' : 'pthreadVC3.dll',
        ]
        foreach name : vcpkgDlls
            fs.copyfile(vcpkgBin / name, name)
        endforeach
    else
        # Handle transitive cjson dependency which is sometimes required by mosquitto public headers (e.g. on macOS)
        cjsonDep = dependency('libcjson', required: false)
        mosquittoDep = dependency('libmosquitto')
        if cjsonDep.found()
            mosquittoDep = declare_dependency(
                dependencies: [mosquittoDep, cjsonDep]
            )
        endif
    endif

    executable(
        'scgserver',
        sources: [
            'src/SCG/Sisi/main_scgserver.cpp',
            'src/SCG/Sisi/MqttClient.cpp',
            'src/SCG/Sisi/RadioMonitor.cpp',
            'src/SCG/Sisi/Server.cpp',
            'src/SCG/Sisi/TestScheduler.cpp',
            'src/SCG/Sisi/TestStorage.cpp',
        ],
        include_directories: [ 'src/' ],
        dependencies: [
            commonLibDep,
            jsonLibDep,
            coreLibDep,
            pipeline3LibDep,
            ssgLibDep,
            scgLibDep,
            mosquittoDep
        ],
        cpp_args: cpp_args + ssg_defines + scg_defines,
        link_args: link_args,
    )
endif

# Make exe available on path, for easier access from build dir
devenv = environment()
devenv.append('PATH', [meson.current_build_dir()])

extra_paths = get_option('devenv_paths')
foreach path : extra_paths
    devenv.prepend('PATH', path)
endforeach

meson.add_devenv(devenv, method: 'append')
