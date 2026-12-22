// SPDX-License-Identifier: MPL-2.0
#include "Block.h"
#include <algorithm>
#include <cmath>

namespace {
constexpr double kTwoPi = 6.283185307179586;
enum { LEVEL, TUNE, FINE, FOLD, FM, OCT, SHAPE }; // block.json's order
} // namespace

void SineFold::prepare(double sampleRate, int, int) { sr_ = sampleRate; } // (nothing to reserve: it has no buffers)

void SineFold::reset(uint32_t seed) {
    phase_ = (seed % 1024u) / 1024.0; // (the seed's own start: the same every time it is given)
    fresh_ = true;                    // (and nothing of the note before: the first control() sets the glides' start)
}

void SineFold::note(float pitch, float, bool) { pitch_ = pitch; }

float SineFold::fold(int shape, float x, float g) {
    if (shape == 0) return std::sin(g * x);                     // the sine folded back on itself (g > 1.57: folds)
    return std::tanh(g * x) / std::tanh(std::max(g, 1e-3f));    // a soft clip: fewer, gentler harmonics
}

void SineFold::control(const float *p, const float *m) {
    const float semis = pitch_ + p[TUNE] + m[TUNE] + 12.f * p[OCT] + (p[FINE] + m[FINE]) * 0.01f;
    const double hz = 440.0 * std::exp2((semis - 69.0) / 12.0);
    step_ = std::min(hz / sr_, 0.45);
    // how far it folds: 1 (plain) to 8, held under what fits below a fifth of the sample rate (the folds make
    // harmonics up to about gain + 1 times the note: no more, so nothing folds back from above Nyquist)
    const float want = 1.f + 7.f * std::clamp(p[FOLD] + m[FOLD], 0.f, 1.f);
    const float room = (float)std::max(1.0, sr_ * 0.2 / std::max(hz, 1.0) - 1.0);
    gainTo_ = std::min(want, room);
    levelTo_ = std::clamp(p[LEVEL] + m[LEVEL], 0.f, 1.f);
    fm_ = std::clamp(p[FM] + m[FM], 0.f, 1.f);
    shape_ = (int)p[SHAPE];
    if (fresh_) level_ = levelTo_, gain_ = gainTo_, fresh_ = false;
}

void SineFold::process(const float *const *in, float *const *out, int n) {
    const float dl = (levelTo_ - level_) / (float)n, dg = (gainTo_ - gain_) / (float)n; // (glides over the control step)
    const float *fm = in ? in[0] : nullptr;
    for (int i = 0; i < n; ++i) {
        level_ += dl;
        gain_ += dg;
        const double ph = phase_ + (fm ? fm_ * 0.25 * fm[i] : 0.0);
        const float y = level_ * fold(shape_, (float)std::sin(kTwoPi * ph), gain_);
        out[0][i] = y;
        out[1][i] = y;
        phase_ += step_;
        phase_ -= std::floor(phase_);
    }
}

int SineFold::picture(float *state, int n) const { // one cycle of the wave as it is now (isvf/Block.hpp: Picture)
    if (n < isvf::block::kPictureHead + 8) return 0;
    const int m = n - isvf::block::kPictureHead;
    float *v = state + isvf::block::kPictureHead;
    state[0] = isvf::block::kPictureLine;
    state[1] = (float)phase_; // (where it is in the cycle)
    for (int i = 0; i < m; ++i) v[i] = fold(shape_, (float)std::sin(kTwoPi * i / m), gainTo_);
    return n;
}

ISVF_BLOCK(SineFold)
