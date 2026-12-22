// SPDX-License-Identifier: MPL-2.0
#include "BlockLoader.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <filesystem>
#include "Utf8Path.h"
#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace isvf::block {
namespace {
constexpr const char *kSuffix = ".isvfblock.so";

std::string checkInfo(const Info &in) {
    if (in.api != kApi) return "it was built for block interface " + std::to_string(in.api) + ", and this engine has " + std::to_string(kApi);
    if (!in.id || !*in.id || !std::strchr(in.id, '.')) return "it has no id (vendor.family.name)";
    if (in.version < 1) return "its blockVersion is under 1";
    if (in.numParams < 0 || in.numParams > 512 || (in.numParams && !in.params)) return "its parameter table is broken";
    for (int i = 0; i < in.numParams; ++i) {
        const auto &p = in.params[i];
        const std::string name = p.id && *p.id ? p.id : "#" + std::to_string(i);
        if (!p.id || !*p.id) return "parameter " + name + " has no id";
        if (!std::isfinite(p.min) || !std::isfinite(p.max) || !std::isfinite(p.def) || p.min > p.max || p.def < p.min || p.def > p.max)
            return "parameter " + name + "'s default is outside its range";
        if (p.type < 0 || p.type > 3) return "parameter " + name + " has a type this engine doesn't know";
        for (int k = 0; k < i; ++k)
            if (!std::strcmp(in.params[k].id, p.id)) return "two parameters are called " + name;
    }
    return {};
}
} // namespace

std::unique_ptr<Loaded> Loaded::open(const std::string &path, std::string &why) {
#if defined(_WIN32)
    // (its own folder is searched for what it needs, not the host's; a file that isn't a plug-in opens no message box)
    std::error_code ec;
    const auto full = std::filesystem::absolute(o1::utf8Path(path), ec);
    DWORD was = 0;
    SetThreadErrorMode(SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX, &was);
    HMODULE h = LoadLibraryExW(full.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    const DWORD e = GetLastError();
    SetThreadErrorMode(was, nullptr);
    if (!h) { why = "it can't be opened (Windows error " + std::to_string(e) + ")"; return nullptr; }
    const auto symbol = [&](const char *n) { return reinterpret_cast<void *>(GetProcAddress(h, n)); };
    const auto close = [&] { FreeLibrary(h); };
#else
    void *h = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!h) {
        const char *e = dlerror();
        why = std::string("it can't be opened: ") + (e ? e : "?");
        return nullptr;
    }
    const auto symbol = [&](const char *n) { return dlsym(h, n); };
    const auto close = [&] { dlclose(h); };
#endif
    auto get = reinterpret_cast<GetInfo>(symbol("isvf_block_info"));
    auto create = reinterpret_cast<Create>(symbol("isvf_block_create"));
    const Info *info = get ? get() : nullptr;
    if (!info || !create) {
        why = "it isn't a block (no isvf_block_info or isvf_block_create)";
        close();
        return nullptr;
    }
    if (auto bad = checkInfo(*info); !bad.empty()) {
        why = bad;
        close();
        return nullptr;
    }
    std::unique_ptr<Loaded> l(new Loaded());
    l->handle_ = h, l->info_ = info, l->create_ = create, l->path_ = path;
    return l;
}

Loaded::~Loaded() {
    // (every Block it made must be gone first: their code is in it)
#if defined(_WIN32)
    if (handle_) FreeLibrary(static_cast<HMODULE>(handle_));
#else
    if (handle_) dlclose(handle_);
#endif
}

int Loaded::param(const char *id) const {
    for (int i = 0; i < info_->numParams; ++i)
        if (!std::strcmp(info_->params[i].id, id)) return i;
    return -1;
}

std::unique_ptr<Block> Loaded::make() const { return std::unique_ptr<Block>(create_ ? create_() : nullptr); }

const char *platform() {
#if defined(__APPLE__)
#define ISVF_OS "macos"
#elif defined(_WIN32)
#define ISVF_OS "windows"
#else
#define ISVF_OS "linux"
#endif
#if defined(__aarch64__) || defined(_M_ARM64)
    return ISVF_OS "-arm64";
#else
    return ISVF_OS "-x86_64";
#endif
#undef ISVF_OS
}

namespace {
// the "id" block.json gives (the first one: the manifest's own, before its parameters')
std::string manifestId(const std::string &package) {
    namespace fs = std::filesystem;
    FILE *f = o1::openToRead(o1::utf8Path(package) / "block.json");
    if (!f) return {};
    std::string t;
    char buf[4096];
    for (size_t n; (n = std::fread(buf, 1, sizeof buf, f)) > 0 && t.size() < (1u << 20);) t.append(buf, n);
    std::fclose(f);
    const size_t k = t.find("\"id\"");
    if (k == std::string::npos) return {};
    const size_t a = t.find('"', t.find(':', k) + 1), b = a == std::string::npos ? a : t.find('"', a + 1);
    return b == std::string::npos ? std::string() : t.substr(a + 1, b - a - 1);
}
} // namespace

std::string packagePlugin(const std::string &package, std::string &why) {
    namespace fs = std::filesystem;
    std::error_code ec;
    if (!fs::is_regular_file(o1::utf8Path(package) / "block.json", ec)) { why = "the package has no block.json"; return {}; }
    const fs::path bin = o1::utf8Path(package) / "bin" / platform();
    for (const auto &e : fs::directory_iterator(bin, ec)) {
        const auto name = o1::utf8Text(e.path().filename());
        if (e.is_regular_file(ec) && name.ends_with(kSuffix)) return o1::utf8Text(e.path());
    }
    why = std::string("the package wasn't built for ") + platform();
    return {};
}

bool packageMatches(const std::string &package, const Loaded &l, std::string &why) {
    const std::string id = manifestId(package);
    if (id == l.info().id) return true;
    why = "its block.json is " + (id.empty() ? std::string("not readable") : id) + ", and its plug-in " + l.info().id;
    return false;
}

std::vector<std::unique_ptr<Loaded>> loadFolder(const std::string &folder, std::vector<std::string> &refused) {
    namespace fs = std::filesystem;
    std::vector<std::unique_ptr<Loaded>> out;
    std::error_code ec;
    std::vector<fs::path> files;
    for (const auto &e : fs::directory_iterator(o1::utf8Path(folder), ec)) {
        const auto name = o1::utf8Text(e.path().filename());
        if (e.is_regular_file(ec) && name.size() > std::strlen(kSuffix) && name.ends_with(kSuffix)) files.push_back(e.path());
        if (e.is_directory(ec) && name.size() > 10 && name.ends_with(".isvfblock")) files.push_back(e.path());
    }
    std::sort(files.begin(), files.end()); // (the same order every time)
    for (const auto &f : files) {
        std::string why;
        const bool package = fs::is_directory(f, ec);
        const std::string path = package ? packagePlugin(o1::utf8Text(f), why) : o1::utf8Text(f);
        if (path.empty()) { refused.push_back(o1::utf8Text(f.filename()) + ": " + why); continue; }
        auto l = Loaded::open(path, why);
        if (l && package && !packageMatches(o1::utf8Text(f), *l, why)) l.reset();
        if (!l) { refused.push_back(o1::utf8Text(f.filename()) + ": " + why); continue; }
        const bool twice = std::any_of(out.begin(), out.end(), [&](auto &o) { return !std::strcmp(o->info().id, l->info().id); });
        if (twice) { refused.push_back(o1::utf8Text(f.filename()) + ": another file has " + l->info().id); continue; }
        out.push_back(std::move(l));
    }
    return out;
}

} // namespace isvf::block
