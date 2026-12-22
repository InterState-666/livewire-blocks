// The block as the engine loads it (core/BlockLoader): its plug-in opens, says of itself what block.json says, and
// plays exactly what the block linked in plays. Run by ctest as <name>_load. Keep this file as it is.
// SPDX-License-Identifier: MPL-2.0
#include <isvf/Block.hpp>
#include "BlockLoader.h"
#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <memory>
#include <string>
#include <vector>

extern "C" isvf::block::Block *isvf_block_create(); // (the block linked in)

namespace {
const isvf::block::ParamInfo kParams[] = {
#include "block_params.inc"
};
constexpr int kN = (int)(sizeof kParams / sizeof *kParams);
int checks = 0, failed = 0;
#define CHECK(c, ...) do { ++checks; if (!(c)) { ++failed; std::printf("FAIL: " __VA_ARGS__); std::printf("\n"); } } while (0)

std::vector<float> play(isvf::block::Block &b, float pitch) {
    constexpr int kCE = isvf::block::kControlEvery, kLen = 48000;
    b.prepare(48000.0, 512, 1);
    b.reset(7);
    b.note(pitch, 0.9f, true);
    std::vector<float> p(kN), m(kN, 0.f), l(kCE), r(kCE), il(kCE, 0.f), ir(kCE, 0.f), out;
    for (int i = 0; i < kN; ++i) p[i] = kParams[i].def;
    const float *in[2] = {il.data(), ir.data()};
    float *o[2] = {l.data(), r.data()};
    for (int at = 0; at < kLen; at += kCE) {
        if (at == kLen / 2) b.note(pitch, 0.9f, false);
        b.control(p.data(), m.data());
        for (int i = 0; i < kCE; ++i) il[i] = ir[i] = 0.5f * (float)std::sin(6.283185307179586 * 220.0 * (at + i) / 48000.0); // (an input to sound)
        b.process(ISVF_BLOCK_HAS_INPUT ? in : nullptr, o, kCE);
        for (int i = 0; i < kCE; ++i) out.push_back(l[i]), out.push_back(r[i]);
    }
    return out;
}
} // namespace

int main(int argc, char **argv) {
    if (argc < 2) { std::printf("usage: <name>_load <the block's .isvfblock.so, or its package folder <name>.isvfblock>\n"); return 2; }
    std::string why, path = argv[1];
    const bool package = std::filesystem::is_directory(path);
    if (package) { // the package: its plug-in for this platform, and its block.json naming the same block
        path = isvf::block::packagePlugin(argv[1], why);
        CHECK(!path.empty(), "the package has no plug-in for %s: %s", isvf::block::platform(), why.c_str());
        if (path.empty()) { std::printf("%d checks, %d failed\n", checks, failed); return 1; }
        std::string none;
        CHECK(isvf::block::packagePlugin(std::string(argv[1]) + "/bin", none).empty(), "a folder without block.json was taken for a package");
        std::vector<std::string> refused;
        const auto parent = std::filesystem::path(argv[1]).parent_path().string();
        const auto all = isvf::block::loadFolder(parent.empty() ? "." : parent, refused);
        bool found = false;
        for (auto &o : all) found |= !std::strcmp(o->info().id, ISVF_BLOCK_ID);
        CHECK(found, "loadFolder didn't open the package");
    }
    auto none = isvf::block::Loaded::open(path + ".missing", why);
    CHECK(!none && !why.empty(), "a file that isn't there opened");

    auto l = isvf::block::Loaded::open(path, why);
    if (l && package) CHECK(isvf::block::packageMatches(argv[1], *l, why), "%s", why.c_str());
    CHECK(l != nullptr, "the plug-in didn't open: %s", why.c_str());
    if (!l) { std::printf("%d checks, %d failed\n", checks, failed); return 1; }
    const auto &in = l->info();
    CHECK(in.api == isvf::block::kApi, "it was built for another interface");
    CHECK(!std::strcmp(in.id, ISVF_BLOCK_ID), "its id is %s, and block.json has %s", in.id, ISVF_BLOCK_ID);
    CHECK(in.version == ISVF_BLOCK_VERSION, "its version is %d, and block.json has %d", in.version, ISVF_BLOCK_VERSION);
    CHECK(in.hasInput == ISVF_BLOCK_HAS_INPUT, "it says the wrong thing of its input");
    CHECK(in.numParams == kN, "it has %d parameters, and block.json %d", in.numParams, kN);
    for (int i = 0; i < kN && i < in.numParams; ++i) {
        const auto &a = in.params[i], &b = kParams[i];
        CHECK(!std::strcmp(a.id, b.id) && a.min == b.min && a.max == b.max && a.def == b.def && a.type == b.type, "parameter %d (%s) isn't block.json's", i, b.id);
        CHECK(l->param(b.id) == i, "param(%s) doesn't find it", b.id);
    }
    CHECK(l->param("no such thing") == -1, "param() finds what isn't there");

    std::unique_ptr<isvf::block::Block> here(isvf_block_create());
    for (float pitch : {36.f, 60.f, 84.f}) {
        auto loaded = l->make();
        CHECK(loaded != nullptr, "make() gave nothing");
        if (!loaded) break;
        const auto a = play(*here, pitch), b = play(*loaded, pitch);
        double peak = 0;
        for (float x : b) peak = std::max(peak, (double)std::fabs(x));
        CHECK(peak > 1e-4, "the loaded block is silent at pitch %.0f", pitch);
        CHECK(a.size() == b.size() && !std::memcmp(a.data(), b.data(), a.size() * sizeof(float)), "the loaded block plays other samples than the block linked in, at pitch %.0f", pitch);
    }
    std::printf("%s: %d checks, %d failed\n", in.id, checks, failed);
    return failed ? 1 : 0;
}
