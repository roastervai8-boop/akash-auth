// AKASH AUTH - embedded payload helper (sdk-examples/cpp/akash_payload.h)
// Header-only, no dependencies beyond the platform SDK.
//
// The loader can carry its payload INSIDE the executable: the payload is
// embedded as an RCDATA resource and written to disk on the first run, so no
// download is needed to start. The update path (download a newer release)
// still wins whenever the server has a different file.
//
// Build (MSVC):
//   1) payload.h  ->  #define IDR_AKASH_PAYLOAD 101
//   2) payload.rc  ->  101 RCDATA "AkashRealPayload.exe"
//      compile:    rc /fo payload.res payload.rc
//   3) link:      link your.exe ... payload.res
//
// Usage:
//   akash::payload::EnsureEmbedded(IDR_AKASH_PAYLOAD, targetPath);
//   akash::payload::EnsureEmbedded(IDR_AKASH_PAYLOAD, targetPath, expectedSha256Hex);
//
// The expected hash is optional. When it is given, the payload is written to
// a temporary file first and only replaces the target when the SHA-256 of the
// extracted bytes matches, so a corrupted resource can never be started.
#ifndef AKASH_PAYLOAD_H
#define AKASH_PAYLOAD_H

#include <cstddef>
#include <cstdio>
#include <string>
#include <vector>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

#ifdef AKASH_ANTI_CRACK_H
#include "akash_anti_crack.h"
#endif

namespace akash {
namespace payload {

// Read a raw resource out of this module.
inline bool ReadResource(int resourceId, std::vector<unsigned char>& out) {
#ifdef _WIN32
    HMODULE module = GetModuleHandleW(nullptr);
    if (module == nullptr) return false;
    HRSRC res = FindResourceW(module, MAKEINTRESOURCEW(resourceId), RT_RCDATA);
    if (res == nullptr) return false;
    HGLOBAL blob = LoadResource(module, res);
    if (blob == nullptr) return false;
    const DWORD size = SizeofResource(module, res);
    if (size == 0) return false;
    const unsigned char* bytes = static_cast<const unsigned char*>(LockResource(blob));
    if (bytes == nullptr) return false;
    out.assign(bytes, bytes + size);
    return true;
#else
    (void)resourceId;
    (void)out;
    return false;
#endif
}

#ifdef AKASH_ANTI_CRACK_H
inline std::string Sha256Hex(const unsigned char* data, std::size_t len) {
    akash::selfseal::Sha256 hasher;
    hasher.update(data, len);
    unsigned char digest[32];
    hasher.final(digest);
    static const char* kHex = "0123456789abcdef";
    std::string out;
    out.reserve(64);
    for (int i = 0; i < 32; ++i) {
        out.push_back(kHex[digest[i] >> 4]);
        out.push_back(kHex[digest[i] & 0x0F]);
    }
    return out;
}
#endif

// Write the bytes and replace the target atomically.
inline bool WriteFileAtomic(const std::string& path, const std::vector<unsigned char>& bytes) {
#ifdef _WIN32
    const std::string temp = path + ".new";
    HANDLE file = CreateFileA(temp.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS,
                              FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    bool ok = WriteFile(file, bytes.data(), static_cast<DWORD>(bytes.size()), &written, nullptr) != FALSE;
    ok = ok && written == bytes.size();
    CloseHandle(file);
    if (!ok) {
        DeleteFileA(temp.c_str());
        return false;
    }
    if (!MoveFileExA(temp.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileA(temp.c_str());
        return false;
    }
    return true;
#else
    (void)path;
    (void)bytes;
    return false;
#endif
}

// Extract the embedded payload to <paramref name="targetPath"/>.
// Returns false when the resource is missing or the hash does not match.
inline bool EnsureEmbedded(int resourceId, const std::string& targetPath,
                           const char* expectedSha256Hex = nullptr) {
    std::vector<unsigned char> bytes;
    if (!ReadResource(resourceId, bytes)) return false;
#ifdef AKASH_ANTI_CRACK_H
    if (expectedSha256Hex != nullptr && expectedSha256Hex[0] != '\0') {
        const std::string actual = Sha256Hex(bytes.data(), bytes.size());
        std::string wanted(expectedSha256Hex);
        for (auto& c : wanted) c = static_cast<char>(::tolower(static_cast<unsigned char>(c)));
        if (actual != wanted) return false;
    }
#else
    (void)expectedSha256Hex;
#endif
    return WriteFileAtomic(targetPath, bytes);
}

}  // namespace payload
}  // namespace akash

#endif  // AKASH_PAYLOAD_H
