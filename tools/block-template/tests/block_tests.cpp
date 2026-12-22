// The checks every catalog block must pass (docs/BLOCK_TEMPLATE.md), wired to the block of this folder. The manifest and
// the faces are checked by `blocks.py template check`; this checks the DSP:
//   1 real-time safety    nothing allocated while it plays
//   2 determinism         the same seed and notes give the same sound twice, and in the opposite order
//   3 block sizes         the same sound at host buffers of 32, 64, 512 and 1024
//   4 sound safety        no NaN, infinity, DC or runaway level at every parameter's min, max and default, at 44.1, 48, 96 kHz
//   5 aliasing            a C0 to C6 sweep at the default settings stays under -60 dB of aliases
//   6 cost                % of one core a voice at unison 1, 4, 8 and 32 (printed as the manifest's "cost", to paste in)
//   7 golden files        its own renders: a later change that alters them must bump blockVersion (then delete golden/)
//   8 picture             what picture() writes is one the screens draw (isvf/Block.hpp: Picture), at every parameter's
//                         min, max and default: a kind, a marker, values in its range
// SPDX-License-Identifier: MPL-2.0
#include "isvf/Block.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <complex>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <new>
#include <string>
#include <vector>

extern "C" isvf::block::Block *isvf_block_create();

namespace {
struct Param { const char *id; float min, max, def; int type; }; // type: 0 float, 1 int, 2 bool, 3 choice
const Param kParams[] = {
#include "block_params.inc"
};
constexpr int kN = (int)(sizeof kParams / sizeof *kParams);
constexpr bool kHasInput = ISVF_BLOCK_HAS_INPUT;
constexpr bool same(const char *a, const char *b) { return *a == *b && (!*a || same(a + 1, b + 1)); }
// a modulator's output is a control value, -1..1 (out[0]), not a sound: it has no DC or aliasing to check
constexpr bool kMod = same(ISVF_BLOCK_FAMILY, "mod");
// an effect, filter or shaper sounds the input (a 220 Hz sine, half level): its harmonics are the input's, not the note's
constexpr bool kOfInput = kHasInput && !same(ISVF_BLOCK_FAMILY, "osc") && !same(ISVF_BLOCK_FAMILY, "source");
constexpr int kCE = isvf::block::kControlEvery;

std::atomic<bool> counting{false};
std::atomic<long> allocations{0};

int checks = 0, failed = 0;
#define CHECK(c, ...) do { ++checks; if (!(c)) { ++failed; std::printf("FAIL: " __VA_ARGS__); std::printf("\n"); } } while (0)

std::vector<float> defaults() {
    std::vector<float> p(kN);
    for (int i = 0; i < kN; ++i) p[i] = kParams[i].def;
    return p;
}

// one note: reset, the note, then host buffers of `host` samples, each cut on the engine's 16-sample grid; stereo
// interleaved. A block with an audio input gets a 220 Hz sine there.
// `fade`: the input sine comes in over 200 ms (the aliasing check: a reverb or a resonance would otherwise ring with the
// click of a sine switched on, which is the click's sound, not something the block made)
void play(isvf::block::Block &b, double sr, float pitch, int samples, int host, uint32_t seed, const std::vector<float> &p, std::vector<float> &o, bool fade = false) {
    static std::vector<float> mods(kN, 0.f), l(kCE), r(kCE), in(kCE); // (made on the first call: the harness allocates nothing while counting)
    float *outs[2] = {l.data(), r.data()};
    const float *ins[2] = {in.data(), in.data()};
    b.reset(seed);
    b.note(pitch, 0.8f, true);
    for (int at = 0; at < samples; at += host) {
        const int end = std::min(samples, at + host);
        for (int s = at; s < end;) {
            if (s % kCE == 0) b.control(p.data(), mods.data());
            const int n = std::min(end, (s / kCE + 1) * kCE) - s;
            for (int i = 0; i < n; ++i) in[i] = 0.5f * (float)std::sin(6.283185307179586 * 220.0 * (s + i) / sr);
            if (fade) // (afterwards: the input is the same sample for sample as without)
                for (int i = 0; i < n && s + i < 0.2 * sr; ++i) in[i] *= (float)(0.5 - 0.5 * std::cos(3.141592653589793 * (s + i) / (0.2 * sr)));
            b.process(kHasInput ? ins : nullptr, outs, n);
            for (int i = 0; i < n; ++i) { o.push_back(l[i]); o.push_back(r[i]); }
            s += n;
        }
    }
}

std::unique_ptr<isvf::block::Block> make(double sr, int maxBlock = 1024) {
    std::unique_ptr<isvf::block::Block> b(isvf_block_create());
    b->prepare(sr, maxBlock, 32);
    return b;
}

void fft(std::vector<std::complex<double>> &a) {
    const size_t n = a.size();
    for (size_t i = 1, j = 0; i < n; ++i) {
        size_t bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) std::swap(a[i], a[j]);
    }
    for (size_t len = 2; len <= n; len <<= 1) {
        const std::complex<double> w = std::polar(1.0, -6.283185307179586 / (double)len);
        for (size_t i = 0; i < n; i += len) {
            std::complex<double> v = 1.0;
            for (size_t k = 0; k < len / 2; ++k, v *= w) {
                const auto x = a[i + k], y = a[i + k + len / 2] * v;
                a[i + k] = x + y;
                a[i + k + len / 2] = x - y;
            }
        }
    }
}
} // namespace

// (every allocation passes here: while `counting`, one is a failure of check 1)
void *operator new(size_t n) {
    if (counting) ++allocations;
    if (void *p = std::malloc(n ? n : 1)) return p;
    throw std::bad_alloc();
}
void operator delete(void *p) noexcept { std::free(p); }
void operator delete(void *p, size_t) noexcept { std::free(p); }

int main(int argc, char **argv) {
    const std::string golden = argc > 1 ? argv[1] : "";
    const auto def = defaults();
    const float notes[] = {36.f, 48.f, 60.f, 72.f, 84.f};
    std::vector<float> o;
    o.reserve(1 << 22);

    { // 1 real-time safety
        auto b = make(48000.0);
        std::vector<float> warm;
        warm.reserve(1 << 16);
        play(*b, 48000.0, 60.f, 4096, 256, 1, def, warm); // (first, so that anything made once is made)
        counting = true;
        o.clear();
        for (float n : notes) play(*b, 48000.0, n, 24000, 256, 7, def, o);
        counting = false;
        CHECK(allocations == 0, "1 real-time safety: %ld allocations while playing", allocations.load());
    }
    { // 2 determinism
        std::vector<std::vector<float>> fwd, rev;
        auto b = make(48000.0);
        for (float n : notes) { std::vector<float> x; play(*b, 48000.0, n, 24000, 256, 42, def, x); fwd.push_back(x); }
        for (int i = 4; i >= 0; --i) { std::vector<float> x; play(*b, 48000.0, notes[i], 24000, 256, 42, def, x); rev.insert(rev.begin(), x); }
        auto c = make(48000.0);
        bool same = true;
        for (int i = 0; i < 5; ++i) { std::vector<float> x; play(*c, 48000.0, notes[i], 24000, 256, 42, def, x); same &= x == fwd[i]; }
        CHECK(fwd == rev, "2 determinism: the notes in the opposite order sound different");
        CHECK(same, "2 determinism: a second block plays them differently");
    }
    { // 3 block sizes
        std::vector<float> first;
        for (int host : {32, 64, 512, 1024}) {
            auto b = make(48000.0, host);
            std::vector<float> x;
            for (float n : notes) play(*b, 48000.0, n, 12000, host, 3, def, x);
            if (first.empty()) first = x;
            CHECK(x == first, "3 block sizes: host buffers of %d differ from 32", host);
        }
    }
    { // 4 sound safety
        for (double sr : {44100.0, 48000.0, 96000.0})
            for (int i = 0; i < kN; ++i)
                for (int k = 0; k < 3; ++k) {
                    auto p = def;
                    p[i] = k == 0 ? kParams[i].min : k == 1 ? kParams[i].max : kParams[i].def;
                    auto b = make(sr);
                    for (float n : {24.f, 60.f, 108.f}) {
                        std::vector<float> x;
                        play(*b, sr, n, (int)sr, 256, 5, p, x);
                        bool finite = true;
                        double peak = 0.0, dc = 0.0;
                        for (size_t s = 0; s < x.size(); ++s) { finite &= std::isfinite(x[s]); peak = std::max(peak, (double)std::fabs(x[s])); }
                        for (size_t s = x.size() / 2; s < x.size(); ++s) dc += x[s];
                        dc /= (double)(x.size() / 2);
                        if (kMod) {
                            CHECK(finite && peak <= 1.0001, "4 sound safety: %s = %g, note %g, %g Hz: a modulator's output %s (peak %g)", kParams[i].id, p[i], n, sr,
                                  finite ? "outside -1..1" : "NaN or infinity", peak);
                            continue;
                        }
                        CHECK(finite && peak < 4.0 && std::fabs(dc) < 0.05, "4 sound safety: %s = %g, note %g, %g Hz: %s (peak %g, DC %g)", kParams[i].id, p[i], n, sr,
                              finite ? "too loud or DC" : "NaN or infinity", peak, dc);
                    }
                }
    }
    { // 5 aliasing: what is not a harmonic of the note, against all of it (a Blackman-Harris window: its leaks are under -92 dB)
        const int n = 8192;
        double worst = -300.0, at = 0.0;
        for (float note = 12.f; note <= 84.f && !kMod; note += 3.f) {
            auto b = make(48000.0);
            std::vector<float> x;
            play(*b, 48000.0, note, 4096 + n, 256, 9, def, x, kOfInput);
            std::vector<std::complex<double>> a(n);
            for (int i = 0; i < n; ++i) {
                const double t = 6.283185307179586 * i / (n - 1);
                const double w = 0.35875 - 0.48829 * std::cos(t) + 0.14128 * std::cos(2 * t) - 0.01168 * std::cos(3 * t);
                a[i] = w * x[2 * (4096 + i)];
            }
            fft(a);
            const double f0 = (kOfInput ? 220.0 : 440.0 * std::exp2((note - 69.0) / 12.0)) * n / 48000.0; // (in bins)
            double all = 0.0, alias = 0.0;
            for (int k = 2; k < n / 2; ++k) {
                const double e = std::norm(a[k]);
                all += e;
                const double h = k / f0;
                if (std::fabs(h - std::max(1.0, std::round(h))) * f0 > 6.0) alias += e; // (further than the window's main lobe from every harmonic)
            }
            if (all > 0.0) {
                const double db = 10.0 * std::log10(std::max(alias / all, 1e-30));
                if (db > worst) worst = db, at = note;
            }
        }
        if (kMod) std::printf("5 aliasing: a modulator (its output is held to -1..1 instead: 4)\n");
        else std::printf("5 aliasing: worst %.1f dB (note %g)%s\n", worst, at, kOfInput ? ", against the input's harmonics" : "");
        CHECK(worst < -60.0, "5 aliasing: %.1f dB at note %g, over -60 dB", worst, at);
    }
    { // 6 cost: a voice of unison u (u blocks) playing 10 s at 48 kHz, as a share of 10 s; the manifest's "cost" form
        std::string line = "\"cost\": {";
        for (int u : {1, 4, 8, 32}) {
            std::vector<std::unique_ptr<isvf::block::Block>> bs;
            for (int i = 0; i < u; ++i) bs.push_back(make(48000.0));
            std::vector<float> x;
            x.reserve(48000 * 20 + 64);
            const auto t0 = std::chrono::steady_clock::now();
            for (auto &b : bs) { x.clear(); play(*b, 48000.0, 60.f, 480000, 256, 1, def, x); }
            const double pc = 100.0 * std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() / 10.0;
            char buf[64];
            std::snprintf(buf, sizeof buf, "%s\"unison%d\": %.3f", u == 1 ? "" : ", ", u, pc);
            line += buf;
            if (u == 1) CHECK(pc < 2.5, "6 cost: %.2f %% of a core a voice, over the 2.5 %% budget", pc);
        }
        std::printf("6 cost (this Mac; for the manifest, measure on an M2): %s, \"unit\": \"%% of an M2 core per voice\"}\n", line.c_str());
    }
    if (!golden.empty()) { // 7 golden files: the five notes at the defaults, and each parameter at its max
        int written = 0, same = 0;
        for (int i = -1; i < kN; ++i) {
            auto p = def;
            if (i >= 0) p[i] = kParams[i].max;
            auto b = make(48000.0);
            std::vector<float> x;
            for (float n : notes) play(*b, 48000.0, n, 12000, 256, 11, p, x);
            const std::string f = golden + "/" + (i < 0 ? std::string("defaults") : std::string(kParams[i].id) + "_max") + ".f32";
            if (FILE *h = std::fopen(f.c_str(), "rb")) {
                std::vector<float> g(x.size() + 1);
                const size_t got = std::fread(g.data(), sizeof(float), g.size(), h);
                std::fclose(h);
                g.resize(got);
                CHECK(g == x, "7 golden files: %s differs: if the change is meant, bump blockVersion and delete golden/", f.c_str());
                same += g == x;
            } else if (FILE *w = std::fopen(f.c_str(), "wb")) {
                std::fwrite(x.data(), sizeof(float), x.size(), w);
                std::fclose(w);
                ++written;
            }
        }
        std::printf("7 golden files: %d the same, %d written\n", same, written);
    }
    { // 8 picture
        int drawn = 0;
        for (int i = -1; i < kN; ++i)
            for (int end = 0; end < (i < 0 ? 1 : 2); ++end) {
                auto p = defaults();
                if (i >= 0) p[i] = end ? kParams[i].max : kParams[i].min;
                auto b = make(48000.0);
                b->reset(1);
                std::vector<float> o;
                play(*b, 48000.0, 60.f, 4096, 256, 1, p, o);
                for (int n : {130, 300}) {
                    std::vector<float> st((size_t)n, 99.f);
                    const int k = b->picture(st.data(), n);
                    if (k == 0) continue;
                    ++drawn;
                    const int kind = (int)st[0];
                    bool ok = k >= isvf::block::kPictureHead + 8 && k <= n && st[0] == (float)kind && kind >= isvf::block::kPictureLine &&
                              kind <= isvf::block::kPictureBars && std::isfinite(st[1]) && st[1] <= 1.f;
                    for (int j = isvf::block::kPictureHead; ok && j < k; ++j)
                        ok = std::isfinite(st[(size_t)j]) && st[(size_t)j] <= 1.0001f && st[(size_t)j] >= (kind == isvf::block::kPictureFill ? -0.0001f : -1.0001f);
                    CHECK(ok, "8 picture: %s = %g: picture(%d) wrote %d values the screens can't draw", i < 0 ? "defaults" : kParams[i].id, i < 0 ? 0.f : p[i], n, k);
                }
            }
        std::printf("8 picture: %d drawn\n", drawn);
    }
    std::printf("block tests: %d checks, %d failed\n", checks, failed);
    return failed ? 1 : 0;
}
