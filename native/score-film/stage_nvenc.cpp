// Windows x64: current WGL context -> CUDA NV12 surfaces -> H.264 elementary stream.
// Only compressed packets are exposed to the host. All calls run on the GL thread.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <cudaGL.h>
#include <nvEncodeAPI.h>
#include <cstdint>
#include <cstdio>
#include <new>
#include <vector>

namespace {
struct Failure {
    char text[320];
    Failure(const char *step, int code) { snprintf(text, sizeof(text), "%s (%d)", step, code); }
};
#define CHECK(expr) do { const int s = (expr); if (s) throw Failure(#expr, s); } while (0)

struct Slot {
    CUdeviceptr device = 0;
    size_t pitch = 0;
    NV_ENC_REGISTERED_PTR registration = nullptr;
    NV_ENC_INPUT_PTR mapped = nullptr;
    NV_ENC_OUTPUT_PTR output = nullptr;
    bool locked = false;
};
struct Encoder {
    static constexpr unsigned count = 4;
    Slot ring[count];
    unsigned width, height;
    uint64_t head = 0, tail = 0;
    HMODULE library = nullptr;
    CUcontext context = nullptr;
    CUgraphicsResource texture = nullptr;
    bool mappedGL = false, ended = false, started = false;
    void *session = nullptr;
    NV_ENCODE_API_FUNCTION_LIST api{};
    std::vector<unsigned char> packet;

    void open(unsigned tex, unsigned w, unsigned h, unsigned fps, unsigned quality) {
        width = w;
        height = h;
        library = LoadLibraryExW(L"nvEncodeAPI64.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!library) throw Failure("NVENC driver", GetLastError());
        auto create = reinterpret_cast<decltype(&NvEncodeAPICreateInstance)>(
            GetProcAddress(library, "NvEncodeAPICreateInstance"));
        if (!create) throw Failure("NVENC API", GetLastError());
        api.version = NV_ENCODE_API_FUNCTION_LIST_VER;
        CHECK(create(&api));
        CHECK(cuInit(0));
        CUdevice device;
        unsigned found = 0;
        CHECK(cuGLGetDevices(&found, &device, 1, CU_GL_DEVICE_LIST_CURRENT_FRAME));
        if (!found) throw Failure("No CUDA device for the current WGL context", 0);
        CHECK(cuCtxCreate(&context, CU_CTX_SCHED_BLOCKING_SYNC, device));
        CHECK(cuGraphicsGLRegisterImage(&texture, tex, GL_TEXTURE_2D, CU_GRAPHICS_REGISTER_FLAGS_READ_ONLY));

        NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS open{};
        open.version = NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS_VER;
        open.deviceType = NV_ENC_DEVICE_TYPE_CUDA;
        open.device = context;
        open.apiVersion = NVENCAPI_VERSION;
        CHECK(api.nvEncOpenEncodeSessionEx(&open, &session));
        NV_ENC_INITIALIZE_PARAMS init{};
        init.version = NV_ENC_INITIALIZE_PARAMS_VER;
        init.encodeGUID = NV_ENC_CODEC_H264_GUID;
        init.presetGUID = NV_ENC_PRESET_P6_GUID;
        init.tuningInfo = NV_ENC_TUNING_INFO_HIGH_QUALITY;
        init.frameRateNum = fps;
        init.frameRateDen = 1;
        init.darWidth = init.encodeWidth = w;
        init.darHeight = init.encodeHeight = h;
        init.enablePTD = 1;
        NV_ENC_PRESET_CONFIG preset{};
        preset.version = NV_ENC_PRESET_CONFIG_VER;
        preset.presetCfg.version = NV_ENC_CONFIG_VER;
        CHECK(api.nvEncGetEncodePresetConfigEx(session, init.encodeGUID, init.presetGUID, init.tuningInfo, &preset));
        auto &cfg = preset.presetCfg;
        init.encodeConfig = &cfg;
        cfg.profileGUID = NV_ENC_H264_PROFILE_HIGH_GUID;
        cfg.gopLength = 2 * fps;
        // A raw Annex B pipe carries no PTS. Keep decode and presentation order identical.
        cfg.frameIntervalP = 1;
        cfg.rcParams.rateControlMode = NV_ENC_PARAMS_RC_VBR;
        cfg.rcParams.targetQuality = static_cast<uint8_t>(quality);
        cfg.rcParams.averageBitRate = cfg.rcParams.maxBitRate = 0;
        cfg.rcParams.enableLookahead = 0;
        cfg.rcParams.lookaheadDepth = 0;
        auto &h264 = cfg.encodeCodecConfig.h264Config;
        h264.idrPeriod = cfg.gopLength;
        h264.repeatSPSPPS = 1;
        h264.outputAUD = 1;
        auto &vui = h264.h264VUIParameters;
        vui.videoSignalTypePresentFlag = vui.colourDescriptionPresentFlag = 1;
        vui.videoFullRangeFlag = 0;
        vui.videoFormat = NV_ENC_VUI_VIDEO_FORMAT_UNSPECIFIED;
        vui.colourPrimaries = NV_ENC_VUI_COLOR_PRIMARIES_BT709;
        vui.transferCharacteristics = NV_ENC_VUI_TRANSFER_CHARACTERISTIC_BT709;
        vui.colourMatrix = NV_ENC_VUI_MATRIX_COEFFS_BT709;
        CHECK(api.nvEncInitializeEncoder(session, &init));
        started = true;
        for (auto &slot : ring) {
            CHECK(cuMemAllocPitch(&slot.device, &slot.pitch, width, height * 3 / 2, 16));
            NV_ENC_REGISTER_RESOURCE reg{};
            reg.version = NV_ENC_REGISTER_RESOURCE_VER;
            reg.resourceType = NV_ENC_INPUT_RESOURCE_TYPE_CUDADEVICEPTR;
            reg.resourceToRegister = reinterpret_cast<void *>(slot.device);
            reg.width = width;
            reg.height = height;
            reg.pitch = static_cast<uint32_t>(slot.pitch);
            reg.bufferFormat = NV_ENC_BUFFER_FORMAT_NV12;
            reg.bufferUsage = NV_ENC_INPUT_IMAGE;
            CHECK(api.nvEncRegisterResource(session, &reg));
            slot.registration = reg.registeredResource;
            NV_ENC_CREATE_BITSTREAM_BUFFER bit{};
            bit.version = NV_ENC_CREATE_BITSTREAM_BUFFER_VER;
            CHECK(api.nvEncCreateBitstreamBuffer(session, &bit));
            slot.output = bit.bitstreamBuffer;
        }
    }

    void encode(NV_ENC_PIC_PARAMS &pic) {
        for (unsigned tries = 0; ; ++tries) {
            const auto status = api.nvEncEncodePicture(session, &pic);
            if (status == NV_ENC_SUCCESS) return;
            if (status != NV_ENC_ERR_ENCODER_BUSY || tries >= 30)
                throw Failure("nvEncEncodePicture", status);
            Sleep(3);
        }
    }

    void submit() {
        Slot &slot = ring[head % count];
        CHECK(cuGraphicsMapResources(1, &texture, nullptr));
        mappedGL = true;
        CUDA_MEMCPY2D copy{};
        copy.srcMemoryType = CU_MEMORYTYPE_ARRAY;
        CHECK(cuGraphicsSubResourceGetMappedArray(&copy.srcArray, texture, 0, 0));
        copy.dstMemoryType = CU_MEMORYTYPE_DEVICE;
        copy.dstDevice = slot.device;
        copy.dstPitch = slot.pitch;
        copy.WidthInBytes = width;
        copy.Height = height * 3 / 2;
        CHECK(cuMemcpy2DAsync(&copy, nullptr));
        CHECK(cuGraphicsUnmapResources(1, &texture, nullptr));
        mappedGL = false;
        CHECK(cuStreamSynchronize(nullptr));

        NV_ENC_MAP_INPUT_RESOURCE input{};
        input.version = NV_ENC_MAP_INPUT_RESOURCE_VER;
        input.registeredResource = slot.registration;
        CHECK(api.nvEncMapInputResource(session, &input));
        slot.mapped = input.mappedResource;
        NV_ENC_PIC_PARAMS pic{};
        pic.version = NV_ENC_PIC_PARAMS_VER;
        pic.inputBuffer = slot.mapped;
        pic.bufferFmt = NV_ENC_BUFFER_FORMAT_NV12;
        pic.inputWidth = width;
        pic.inputHeight = height;
        pic.inputPitch = static_cast<uint32_t>(slot.pitch);
        pic.inputTimeStamp = head;
        pic.inputDuration = 1;
        pic.outputBitstream = slot.output;
        pic.pictureStruct = NV_ENC_PIC_STRUCT_FRAME;
        encode(pic);
        ++head;
    }

    void drain() {
        NV_ENC_PIC_PARAMS end{};
        end.version = NV_ENC_PIC_PARAMS_VER;
        end.encodePicFlags = NV_ENC_PIC_FLAG_EOS;
        encode(end);
        ended = true;
    }

    void receive() {
        Slot &slot = ring[tail % count];
        NV_ENC_LOCK_BITSTREAM lock{};
        lock.version = NV_ENC_LOCK_BITSTREAM_VER;
        lock.outputBitstream = slot.output;
        CHECK(api.nvEncLockBitstream(session, &lock));
        slot.locked = true;
        auto *start = static_cast<unsigned char *>(lock.bitstreamBufferPtr);
        if (!start || !lock.bitstreamSizeInBytes) throw Failure("Empty H.264 access unit", 0);
        packet.assign(start, start + lock.bitstreamSizeInBytes);
        CHECK(api.nvEncUnlockBitstream(session, slot.output));
        slot.locked = false;
        CHECK(api.nvEncUnmapInputResource(session, slot.mapped));
        slot.mapped = nullptr;
        ++tail;
    }

    ~Encoder() {
        if (started && !ended) {
            try { drain(); } catch (...) {}
        }
        if (mappedGL) cuGraphicsUnmapResources(1, &texture, nullptr);
        for (auto &s : ring) {
            if (s.locked) api.nvEncUnlockBitstream(session, s.output);
            if (s.mapped) api.nvEncUnmapInputResource(session, s.mapped);
            if (s.registration) api.nvEncUnregisterResource(session, s.registration);
            if (s.output) api.nvEncDestroyBitstreamBuffer(session, s.output);
        }
        if (session) api.nvEncDestroyEncoder(session);
        for (auto &s : ring) if (s.device) cuMemFree(s.device);
        if (texture) cuGraphicsUnregisterResource(texture);
        if (context) cuCtxDestroy(context);
        if (library) FreeLibrary(library);
    }
};
}

#define EXPORT extern "C" __declspec(dllexport)
EXPORT Encoder *stage_open(unsigned tex, unsigned w, unsigned h, unsigned fps, unsigned quality, char *err) {
    Encoder *e = nullptr;
    try {
        e = new Encoder;
        e->open(tex, w, h, fps, quality);
        return e;
    } catch (const Failure &f) { strcpy_s(err, 320, f.text); }
      catch (...) { strcpy_s(err, 320, "NVENC allocation failed"); }
    delete e;
    return nullptr;
}
EXPORT int stage_packet(Encoder *e, int flush, const unsigned char **data, char *err) {
    try {
        if (flush) {
            if (!e->ended) e->drain();
            if (e->head == e->tail) return 0;
        } else {
            e->submit();
            if (e->head - e->tail < Encoder::count) return 0;
        }
        e->receive();
        *data = e->packet.data();
        return static_cast<int>(e->packet.size());
    } catch (const Failure &f) { strcpy_s(err, 320, f.text); }
      catch (...) { strcpy_s(err, 320, "NVENC packet allocation failed"); }
    return -1;
}
EXPORT void stage_close(Encoder *e) { delete e; }
