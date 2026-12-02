// Standalone verification harness for akash_anti_crack.h.
// Build: g++ -std=c++17 -O2 -o anti_crack_test anti_crack_test.cpp
// Covers: XOR string encryption, SHA-256 known vectors, anti-debug battery,
// binary self-seal, and the canonical decision message format.

#include "akash_anti_crack.h"

#include <cstdio>
#include <string>

static int failures = 0;

static void check(const char* label, bool ok, const std::string& detail = "") {
    std::printf("%s %s%s%s\n", ok ? "PASS" : "FAIL", label,
                detail.empty() ? "" : ": ", detail.c_str());
    if (!ok) ++failures;
}

static std::string toHex(const unsigned char* data, std::size_t n) {
    static const char* digits = "0123456789abcdef";
    std::string out;
    out.reserve(n * 2);
    for (std::size_t i = 0; i < n; ++i) {
        out.push_back(digits[data[i] >> 4]);
        out.push_back(digits[data[i] & 0x0F]);
    }
    return out;
}

int main() {
    // --- 1. XOR string encryption -----------------------------------------
    // Decrypts correctly at runtime.
    check("xor string roundtrip", AKASH_X("https://example.invalid/api") == "https://example.invalid/api");
    check("xor reason roundtrip", AKASH_X("DEBUGGER_DETECTED") == "DEBUGGER_DETECTED");
    check("xor empty roundtrip", AKASH_X("") == "");

    // Different call sites encrypt differently (per-line seed).
    const std::string a = AKASH_X("same-payload");
    const std::string b = AKASH_X("same-payload");
    check("independent call sites", a == b && a == "same-payload");

    // use() hands over a C string and wipes the buffer afterwards.
    const std::string viaCall = AKASH_X_CALL("stack-secret", [](const char* s) {
        return std::string(s);
    });
    check("AKASH_X_CALL roundtrip", viaCall == "stack-secret");

    // The plaintext must not survive in this binary's read-only data. The
    // only occurrence of the marker is inside AKASH_X, so if the compiler
    // materialized the literal it would be findable in the image. The expected
    // value is stored XOR-encoded so the test itself never embeds the
    // plaintext bytes contiguously.
    static const unsigned char kMarkerEnc[] = {
        0x90, 0xB2, 0xF3, 0xE7, 0x9A, 0x86, 0x8B, 0x83, 0x84, 0x9E, 0x8F, 0x92,
        0x9E, 0xE7, 0x87, 0x8B, 0x98, 0x81, 0x8F, 0x98, 0xE7, 0xBB, 0xFD,
    };
    std::string marker;
    marker.reserve(sizeof(kMarkerEnc));
    for (unsigned char c : kMarkerEnc) marker.push_back(static_cast<char>(c ^ 0xCA));

    const auto* base = reinterpret_cast<const unsigned char*>(GetModuleHandleW(nullptr));
    const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
    const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS*>(base + dos->e_lfanew);
    const auto* section = IMAGE_FIRST_SECTION(nt);
    bool markerInImage = false;
    const std::size_t markerLen = marker.size();
    for (unsigned i = 0; i < nt->FileHeader.NumberOfSections; ++i) {
        std::size_t off = section[i].VirtualAddress;
        std::size_t size = section[i].Misc.VirtualSize ? section[i].Misc.VirtualSize
                                                       : section[i].SizeOfRawData;
        if (off >= nt->OptionalHeader.SizeOfImage) continue;
        if (size > nt->OptionalHeader.SizeOfImage - off) size = nt->OptionalHeader.SizeOfImage - off;
        const auto* hay = base + off;
        for (std::size_t p = 0; p + markerLen <= size; ++p) {
            if (std::memcmp(hay + p, marker.data(), markerLen) == 0) {
                markerInImage = true;
                break;
            }
        }
        if (markerInImage) break;
    }
    const std::string encryptedMarker = AKASH_X("Zx9-PLAINTEXT-MARKER-q7");
    check("marker decodes", encryptedMarker == marker, encryptedMarker);
    check("plaintext absent from image", !markerInImage);

    // --- 2. SHA-256 known vectors (FIPS 180-4) ----------------------------
    akash::selfseal::Sha256 sha;
    unsigned char digest[32] = {};
    sha.final(digest);
    check("sha256 empty vector",
          toHex(digest, 32) ==
              "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          toHex(digest, 32));

    akash::selfseal::Sha256 sha2;
    sha2.update("abc", 3);
    sha2.final(digest);
    check("sha256 abc vector",
          toHex(digest, 32) ==
              "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
          toHex(digest, 32));

    // Multi-block input (56+ bytes forces the padding branch).
    akash::selfseal::Sha256 sha3;
    const char* longInput =
        "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
    sha3.update(longInput, std::strlen(longInput));
    sha3.final(digest);
    check("sha256 multi-block vector",
          toHex(digest, 32) ==
              "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
          toHex(digest, 32));

    // --- 3. Anti-debug battery (clean process must pass) ------------------
    const std::string reason = akash::antidebug::detectReason();
    check("clean process not flagged", reason.empty(), reason);
    // enforceOrExit() must return (not terminate) when clean.
    akash::antidebug::enforceOrExit();
    check("enforceOrExit returns when clean", true);

    // --- 4. Binary self-seal ----------------------------------------------
    check("seal captures image", akash::selfseal::seal());
    check("verify after seal", akash::selfseal::verify() == akash::selfseal::SealStatus::Ok);
    // Simulate a patched image: corrupt the stored seal, verify must fail.
    akash::selfseal::g_seal[0] ^= 0xFF;
    check("tampered image detected",
          akash::selfseal::verify() == akash::selfseal::SealStatus::Tampered);
    akash::selfseal::g_seal[0] ^= 0xFF;
    check("restored image verifies",
          akash::selfseal::verify() == akash::selfseal::SealStatus::Ok);
    // A second seal over the same image is deterministic.
    unsigned char first[32], second[32];
    check("image hash deterministic",
          akash::selfseal::computeImageHash(first) &&
              akash::selfseal::computeImageHash(second) &&
              std::memcmp(first, second, 32) == 0);

    // --- 5. Decision message contract -------------------------------------
    // Must match the server's build_decision_message() byte for byte.
    check("decision message valid",
          akash::buildDecisionMessage("app_abc123", "1.0.0", "AKSH-KEY", "dev-1", "nonce9",
                                      1700000000, true, "OK") ==
              "app_abc123|1.0.0|AKSH-KEY|dev-1|nonce9|1700000000|1:OK");
    check("decision message invalid",
          akash::buildDecisionMessage("app_abc123", "1.0.0", "", "", "nonce9", 1700000000, false,
                                      "KEY_BANNED") ==
              "app_abc123|1.0.0|||nonce9|1700000000|0:KEY_BANNED");
    check("decision message empty fields",
          akash::buildDecisionMessage("app_abc123", "", "", "", "", 42, false, "INVALID_APP") ==
              "app_abc123|||||42|0:INVALID_APP");

    if (failures == 0) {
        std::printf("\nALL CHECKS PASSED\n");
        return 0;
    }
    std::printf("\n%d CHECK(S) FAILED\n", failures);
    return 1;
}
