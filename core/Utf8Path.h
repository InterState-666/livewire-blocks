// Paths between the engine's strings, which are UTF-8 as JUCE's and the C API's are, and std::filesystem. On macOS both
// are the same bytes; on Windows a plain std::string would be read in the PC's own code page, and a folder such as
// C:\Users\José would not be found.
// SPDX-License-Identifier: MPL-2.0
#pragma once
#include <cstdio>
#include <filesystem>
#include <string>

namespace o1 {

inline std::filesystem::path utf8Path(const std::string &s) { return std::filesystem::path(std::u8string(s.begin(), s.end())); }
inline std::string utf8Text(const std::filesystem::path &p) {
    const auto u = p.u8string();
    return std::string(u.begin(), u.end());
}
inline FILE *openToRead(const std::filesystem::path &p) {
#if defined(_WIN32)
    return _wfopen(p.c_str(), L"rb");
#else
    return std::fopen(p.c_str(), "rb");
#endif
}

} // namespace o1
