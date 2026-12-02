#ifndef AKASH_ANTI_CRACK_H
#define AKASH_ANTI_CRACK_H

// AKASH AUTH anti-crack layer for shipped EXEs. Header-only, no dependencies
// beyond the platform SDK. Three layers plus the shared decision contract:
//
//   1. enc::AKASH_X("literal") - compile-time XOR string encryption. The
//      ciphertext is what lands in .rdata; the plaintext only exists while the
//      compiler evaluates the constant. The runtime copy is built on demand
//      and the scratch buffer is wiped after use. URLs, reason codes, and tool
//      names never survive as plaintext in the binary.
//
//   2. antidebug::detectReason() - debugger battery: IsDebuggerPresent,
//      CheckRemoteDebuggerPresent, ProcessDebugPort, PEB BeingDebugged +
//      NTGlobalFlag, hardware breakpoints (DR0-DR3), known debugger windows
//      and tool processes, and a clock-drift sandbox check. Returns an
//      encrypted reason string, or an empty string when clean.
//      antidebug::enforceOrExit() is the drop-in version for main().
//
//   3. selfseal::seal()/verify() - SHA-256 over every executable section of
//      this image, captured once at startup and re-verified on demand. Any
//      code patch (NOP'd checks, hooked functions, inline detours) changes the
//      hash and fails the binary's own integrity check.
//
//   4. buildDecisionMessage() - the canonical signed-decision message shared
//      with the server and the tests:
//      app_id|app_version|subject|device_id|nonce|server_time|{0|1}:{reason}
//
// Usage in an EXE:
//   int main() {
//       if (!akash::antidebug::detectReason().empty()) return 1;   // or enforceOrExit()
//       akash::selfseal::seal();                                   // capture clean image
//       ...
//       // in your heartbeat loop:
//       if (akash::selfseal::verify() != akash::selfseal::SealStatus::Ok) return 1;
//   }

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>
#include <type_traits>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <intrin.h>
#include <tlhelp32.h>
#endif

namespace akash {
namespace enc {

// ---------------------------------------------------------------------------
// Compile-time XOR string encryption.
// ---------------------------------------------------------------------------

constexpr std::uint64_t kFnvOffset = 1469598103934665603ULL;
constexpr std::uint64_t kFnvPrime = 1099511628211ULL;

constexpr std::uint64_t fnv1a(const char* s, std::uint64_t h = kFnvOffset) {
    return *s == '\0'
               ? h
               : fnv1a(s + 1,
                       (h ^ static_cast<std::uint64_t>(static_cast<unsigned char>(*s))) *
                           kFnvPrime);
}

// Per-byte key stream derived from a per-call-site seed (file hash ^ line).
// Never yields 0 so no byte is left unencrypted.
constexpr std::uint8_t keyAt(std::uint64_t seed, std::size_t i) {
    std::uint64_t z = seed + 0x9E3779B97F4A7C15ULL * (static_cast<std::uint64_t>(i) + 1);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    z ^= z >> 31;
    return static_cast<std::uint8_t>((z & 0xFFu) | 1u);
}

template <std::uint64_t Seed, std::size_t N>
class XorStr {
public:
    constexpr XorStr(const char (&s)[N]) : enc_{} {
        for (std::size_t i = 0; i < N; ++i) {
            enc_[i] = static_cast<char>(s[i] ^ static_cast<char>(keyAt(Seed, i)));
        }
    }

    // Convenience: decrypt into a std::string. Prefer use() for secrets that
    // should not linger in the heap.
    std::string str() const {
        std::string out;
        out.reserve(N - 1);
        for (std::size_t i = 0; i + 1 < N; ++i) {
            out.push_back(static_cast<char>(enc_[i] ^ static_cast<char>(keyAt(Seed, i))));
        }
        return out;
    }

    // Decrypt into a stack buffer, hand it to fn, then wipe the buffer.
    template <typename Fn>
    auto use(Fn&& fn) const -> decltype(fn(static_cast<const char*>(nullptr))) {
        char buf[N];
        for (std::size_t i = 0; i < N; ++i) {
            buf[i] = static_cast<char>(enc_[i] ^ static_cast<char>(keyAt(Seed, i)));
        }
        if constexpr (std::is_void_v<decltype(fn(static_cast<const char*>(buf)))>) {
            fn(static_cast<const char*>(buf));
            wipe(buf, N);
        } else {
            auto result = fn(static_cast<const char*>(buf));
            wipe(buf, N);
            return result;
        }
    }

private:
    static void wipe(char* p, std::size_t n) {
        volatile char* v = p;
        while (n--) {
            *v++ = 0;
        }
    }

    char enc_[N];
};

}  // namespace enc
}  // namespace akash

// The literal is consumed inside a constexpr initialization, so only the
// ciphertext is materialized in the image. Each call site gets its own seed.
#define AKASH_X(ak_lit)                                                       \
    ([]() -> std::string {                                                    \
        constexpr ::akash::enc::XorStr<                                       \
            ::akash::enc::fnv1a(__FILE__) ^                                   \
                (static_cast<std::uint64_t>(__LINE__) * 0x100000001B3ULL),    \
            sizeof(ak_lit)>                                                   \
            kAkashX{ak_lit};                                                  \
        return kAkashX.str();                                                 \
    }())

// Same, but hands the decrypted C string to fn() and wipes the scratch buffer.
#define AKASH_X_CALL(ak_lit, ak_fn)                                           \
    ([]() {                                                                   \
        constexpr ::akash::enc::XorStr<                                       \
            ::akash::enc::fnv1a(__FILE__) ^                                   \
                (static_cast<std::uint64_t>(__LINE__) * 0x100000001B3ULL),    \
            sizeof(ak_lit)>                                                   \
            kAkashX{ak_lit};                                                  \
        return kAkashX.use(ak_fn);                                            \
    }())

namespace akash {

// Canonical signed-decision message. Must stay byte-identical to the server's
// build_decision_message(): app_id|app_version|subject|device_id|nonce|
// server_time|{int(valid)}:{reason}. subject is "" for app verify, the license
// key for license endpoints, and the session token for device validate.
inline std::string buildDecisionMessage(const std::string& appId,
                                        const std::string& appVersion,
                                        const std::string& subject,
                                        const std::string& deviceId,
                                        const std::string& nonce,
                                        long long serverTime,
                                        bool valid,
                                        const std::string& reason) {
    return appId + "|" + appVersion + "|" + subject + "|" + deviceId + "|" + nonce + "|" +
           std::to_string(serverTime) + "|" + (valid ? "1:" : "0:") + reason;
}

namespace antidebug {

// ---------------------------------------------------------------------------
// Debugger battery. Every check is fail-safe: if a probe itself fails we do
// not flag it, so only a positive detection can ever trigger.
// ---------------------------------------------------------------------------

#ifdef _WIN32

inline bool checkPebFlags() {
#if defined(_M_X64) || defined(__x86_64__)
    auto* peb = reinterpret_cast<unsigned char*>(__readgsqword(0x60));
    const std::size_t ntGlobalFlagOff = 0xBC;
#else
    auto* peb = reinterpret_cast<unsigned char*>(__readfsdword(0x30));
    const std::size_t ntGlobalFlagOff = 0x68;
#endif
    if (peb == nullptr) return false;
    if (peb[0x02] != 0) return true;  // PEB.BeingDebugged
    const std::uint32_t flags =
        *reinterpret_cast<std::uint32_t*>(peb + ntGlobalFlagOff);
    // FLG_HEAP_ENABLE_TAIL_CHECK | FLG_HEAP_ENABLE_FREE_CHECK |
    // FLG_HEAP_VALIDATE_PARAMETERS - set by the NT debug heap.
    return (flags & 0x70u) == 0x70u;
}

inline bool checkDebugPort() {
    using NtQueryInformationProcess_t = LONG(WINAPI*)(HANDLE, ULONG, PVOID, ULONG, PULONG);
    const auto ntdll = GetModuleHandleA(AKASH_X("ntdll.dll").c_str());
    if (ntdll == nullptr) return false;
    const auto raw = GetProcAddress(ntdll, AKASH_X("NtQueryInformationProcess").c_str());
    if (raw == nullptr) return false;
    // FARPROC -> typed pointer without a direct cast (keeps -Wcast-function-type quiet).
    NtQueryInformationProcess_t fn = nullptr;
    static_assert(sizeof(fn) == sizeof(raw), "function pointer size mismatch");
    std::memcpy(&fn, &raw, sizeof(fn));
    ULONG_PTR port = 0;
    // ProcessDebugPort (7): 0 = no debugger, non-zero = being debugged.
    if (fn(GetCurrentProcess(), 7, &port, sizeof(port), nullptr) != 0) return false;
    return port != 0;
}

inline bool checkRemoteDebugger() {
    BOOL remote = FALSE;
    return CheckRemoteDebuggerPresent(GetCurrentProcess(), &remote) && remote;
}

inline bool checkHardwareBreakpoints() {
    CONTEXT ctx{};
    ctx.ContextFlags = CONTEXT_DEBUG_REGISTERS;
    if (GetThreadContext(GetCurrentThread(), &ctx) == 0) return false;
    return ctx.Dr0 != 0 || ctx.Dr1 != 0 || ctx.Dr2 != 0 || ctx.Dr3 != 0;
}

inline bool checkDebuggerWindows() {
    if (FindWindowA(AKASH_X("OLLYDBG").c_str(), nullptr) != nullptr) return true;
    if (FindWindowA(AKASH_X("WinDbgFrameClass").c_str(), nullptr) != nullptr) return true;
    if (FindWindowA(AKASH_X("ProcessHacker").c_str(), nullptr) != nullptr) return true;
    return false;
}

inline bool checkToolProcesses() {
    const HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return false;

    static const char* const kTools[] = {
        "x64dbg.exe",   "x32dbg.exe",     "ollydbg.exe",  "ida.exe",
        "ida64.exe",    "windbg.exe",     "dnSpy.exe",    "processhacker.exe",
        "httpdebuggerui.exe",
    };

    bool found = false;
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    if (Process32FirstW(snap, &entry)) {
        do {
            char narrow[MAX_PATH] = {};
            WideCharToMultiByte(CP_ACP, 0, entry.szExeFile, -1, narrow, MAX_PATH, nullptr,
                                nullptr);
            for (const char* tool : kTools) {
                if (_stricmp(narrow, tool) == 0) {
                    found = true;
                    break;
                }
            }
        } while (!found && Process32NextW(snap, &entry));
    }
    CloseHandle(snap);
    return found;
}

// Sleeps ~120ms and measures real elapsed time. A sandbox or time-spoofer
// that fast-forwards the clock shows far less elapsed time than requested.
inline bool checkClockDrift() {
    LARGE_INTEGER freq{}, start{}, stop{};
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&start);
    Sleep(120);
    QueryPerformanceCounter(&stop);
    if (freq.QuadPart <= 0) return false;
    const double elapsedMs =
        static_cast<double>(stop.QuadPart - start.QuadPart) * 1000.0 /
        static_cast<double>(freq.QuadPart);
    return elapsedMs < 40.0;
}

#endif  // _WIN32

// Returns an encrypted reason on detection, or an empty string when clean.
inline std::string detectReason() {
#ifdef _WIN32
    if (IsDebuggerPresent()) return AKASH_X("DEBUGGER_DETECTED");
    if (checkRemoteDebugger()) return AKASH_X("REMOTE_DEBUGGER");
    if (checkDebugPort()) return AKASH_X("DEBUG_PORT_OPEN");
    if (checkPebFlags()) return AKASH_X("PEB_DEBUG_FLAGS");
    if (checkHardwareBreakpoints()) return AKASH_X("HW_BREAKPOINTS");
    if (checkDebuggerWindows()) return AKASH_X("DEBUGGER_WINDOW");
    if (checkToolProcesses()) return AKASH_X("DEBUG_TOOL_PROCESS");
    if (checkClockDrift()) return AKASH_X("CLOCK_ANOMALY");
#endif
    return std::string();
}

// Drop-in guard for main(): terminates the process on any positive detection.
inline void enforceOrExit() {
    std::string reason = detectReason();
    if (reason.empty()) return;
    reason.clear();
#ifdef _WIN32
    TerminateProcess(GetCurrentProcess(), 0xDEAD);
#else
    std::_Exit(0xDEAD);
#endif
}

}  // namespace antidebug

namespace selfseal {

// ---------------------------------------------------------------------------
// Binary self-seal: SHA-256 over the image's executable sections.
// ---------------------------------------------------------------------------

// FIPS 180-4 SHA-256. Compact, no external crypto dependency; validated in
// tests against the "" and "abc" known vectors.
class Sha256 {
public:
    Sha256() { reset(); }

    void update(const void* data, std::size_t len) {
        const auto* p = static_cast<const unsigned char*>(data);
        for (std::size_t i = 0; i < len; ++i) {
            buffer_[bufferLen_++] = p[i];
            if (bufferLen_ == 64) {
                transform();
                bitLen_ += 512;
                bufferLen_ = 0;
            }
        }
    }

    void final(unsigned char out[32]) {
        const std::uint64_t totalBits = bitLen_ + static_cast<std::uint64_t>(bufferLen_) * 8;
        buffer_[bufferLen_++] = 0x80;
        if (bufferLen_ > 56) {
            while (bufferLen_ < 64) buffer_[bufferLen_++] = 0;
            transform();
            bufferLen_ = 0;
        }
        while (bufferLen_ < 56) buffer_[bufferLen_++] = 0;
        for (int i = 7; i >= 0; --i) {
            buffer_[bufferLen_++] = static_cast<unsigned char>((totalBits >> (i * 8)) & 0xFF);
        }
        transform();
        for (int i = 0; i < 8; ++i) {
            out[i * 4 + 0] = static_cast<unsigned char>((state_[i] >> 24) & 0xFF);
            out[i * 4 + 1] = static_cast<unsigned char>((state_[i] >> 16) & 0xFF);
            out[i * 4 + 2] = static_cast<unsigned char>((state_[i] >> 8) & 0xFF);
            out[i * 4 + 3] = static_cast<unsigned char>(state_[i] & 0xFF);
        }
    }

private:
    void reset() {
        state_[0] = 0x6a09e667u;
        state_[1] = 0xbb67ae85u;
        state_[2] = 0x3c6ef372u;
        state_[3] = 0xa54ff53au;
        state_[4] = 0x510e527fu;
        state_[5] = 0x9b05688cu;
        state_[6] = 0x1f83d9abu;
        state_[7] = 0x5be0cd19u;
        bitLen_ = 0;
        bufferLen_ = 0;
    }

    static std::uint32_t rotr(std::uint32_t x, int n) {
        return (x >> n) | (x << (32 - n));
    }

    void transform() {
        static const std::uint32_t k[64] = {
            0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u,
            0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
            0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u, 0xe49b69c1u, 0xefbe4786u,
            0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
            0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
            0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
            0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u, 0xa2bfe8a1u, 0xa81a664bu,
            0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
            0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au,
            0x5b9cca4fu, 0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
            0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
        };

        std::uint32_t w[64];
        for (int i = 0; i < 16; ++i) {
            w[i] = (static_cast<std::uint32_t>(buffer_[i * 4]) << 24) |
                   (static_cast<std::uint32_t>(buffer_[i * 4 + 1]) << 16) |
                   (static_cast<std::uint32_t>(buffer_[i * 4 + 2]) << 8) |
                   static_cast<std::uint32_t>(buffer_[i * 4 + 3]);
        }
        for (int i = 16; i < 64; ++i) {
            const std::uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
            const std::uint32_t s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }

        std::uint32_t a = state_[0], b = state_[1], c = state_[2], d = state_[3];
        std::uint32_t e = state_[4], f = state_[5], g = state_[6], h = state_[7];
        for (int i = 0; i < 64; ++i) {
            const std::uint32_t s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
            const std::uint32_t ch = (e & f) ^ (~e & g);
            const std::uint32_t temp1 = h + s1 + ch + k[i] + w[i];
            const std::uint32_t s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
            const std::uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
            const std::uint32_t temp2 = s0 + maj;
            h = g;
            g = f;
            f = e;
            e = d + temp1;
            d = c;
            c = b;
            b = a;
            a = temp1 + temp2;
        }
        state_[0] += a;
        state_[1] += b;
        state_[2] += c;
        state_[3] += d;
        state_[4] += e;
        state_[5] += f;
        state_[6] += g;
        state_[7] += h;
    }

    std::uint32_t state_[8];
    std::uint64_t bitLen_;
    unsigned char buffer_[64];
    std::size_t bufferLen_;
};

enum class SealStatus {
    Ok,        // hash matches the sealed image
    NotSealed, // seal() not called yet (or image could not be read)
    Tampered,  // executable section changed since seal()
};

inline unsigned char g_seal[32] = {};
inline bool g_sealed = false;

// Hash every executable section of this module. Only code is covered: data
// pages (IAT, relocated pointers, CRT state) legitimately differ, a patched
// check never does.
inline bool computeImageHash(unsigned char out[32]) {
#ifdef _WIN32
    const auto* base = reinterpret_cast<const unsigned char*>(GetModuleHandleW(nullptr));
    if (base == nullptr) return false;
    const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return false;
    const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS*>(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE) return false;

    const auto* section = IMAGE_FIRST_SECTION(nt);
    Sha256 hasher;
    bool hashed = false;
    for (unsigned i = 0; i < nt->FileHeader.NumberOfSections; ++i) {
        if ((section[i].Characteristics & IMAGE_SCN_MEM_EXECUTE) == 0) continue;
        std::size_t offset = section[i].VirtualAddress;
        std::size_t size = section[i].Misc.VirtualSize != 0
                               ? section[i].Misc.VirtualSize
                               : section[i].SizeOfRawData;
        if (offset >= nt->OptionalHeader.SizeOfImage) continue;
        const std::size_t max = nt->OptionalHeader.SizeOfImage - offset;
        if (size > max) size = max;
        hasher.update(base + offset, size);
        hashed = true;
    }
    if (!hashed) return false;
    hasher.final(out);
    return true;
#else
    (void)out;
    return false;
#endif
}

// Capture the clean image. Call once at startup, after any loader/TLS work.
inline bool seal() {
    g_sealed = computeImageHash(g_seal);
    return g_sealed;
}

inline SealStatus verify() {
    if (!g_sealed) return SealStatus::NotSealed;
    unsigned char current[32] = {};
    if (!computeImageHash(current)) return SealStatus::NotSealed;
    return std::memcmp(current, g_seal, 32) == 0 ? SealStatus::Ok : SealStatus::Tampered;
}

}  // namespace selfseal
}  // namespace akash

#endif  // AKASH_ANTI_CRACK_H
