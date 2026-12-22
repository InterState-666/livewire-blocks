// SPDX-License-Identifier: MPL-2.0
#include "Block.h"
#include <algorithm>
#include <cmath>

namespace {
enum { RATE, SHAPE, DEPTH, START, PHASE }; // block.json's order
constexpr double kTwoPi = 6.283185307179586;
}

float Wobble::next() { // -1 .. 1 (xorshift32)
    rng_ ^= rng_ << 13;
    rng_ ^= rng_ >> 17;
    rng_ ^= rng_ << 5;
    return (float)(rng_ >> 8) / 8388608.f - 1.f;
}

void Wobble::reset(uint32_t seed) {
    rng_ = seed * 2654435761u | 1u;
    fresh_ = true;
}

void Wobble::control(const float *p, const float *m) {
    step_ = std::clamp((double)(p[RATE] + m[RATE]), 0.01, 40.0) / sr_;
    depth_ = std::clamp(p[DEPTH] + m[DEPTH], 0.f, 1.f);
    shape_ = (int)p[SHAPE];
    if (fresh_) {
        phase_ = p[START] > 0.5f ? (double)std::clamp(p[PHASE], 0.f, 1.f) : 0.5 + 0.5 * next(); // (free: the seed's own start)
        from_ = next();
        to_ = next();
        fresh_ = false;
    }
}

float Wobble::wave(double ph) const {
    switch (shape_) {
    case 0: return (float)std::sin(kTwoPi * ph);
    case 1: return (float)(ph < 0.5 ? 4.0 * ph - 1.0 : 3.0 - 4.0 * ph);
    case 2: return (float)(2.0 * ph - 1.0);
    case 3: return ph < 0.5 ? 1.f : -1.f;
    case 4: return from_;
    default: { const float t = (float)ph, s = t * t * (3.f - 2.f * t); return from_ + s * (to_ - from_); }
    }
}

void Wobble::process(const float *const *, float *const *out, int n) {
    for (int i = 0; i < n; ++i) {
        const float v = std::clamp(depth_ * wave(phase_), -1.f, 1.f);
        out[0][i] = v;
        out[1][i] = v;
        phase_ += step_;
        if (phase_ >= 1.0) { phase_ -= std::floor(phase_); from_ = to_; to_ = next(); } // (a new random step each turn)
    }
}

int Wobble::picture(float *state, int n) const { // one turn of the shape (the random ones: where they are going), and where it is
    if (n < isvf::block::kPictureHead + 8) return 0;
    const int m = n - isvf::block::kPictureHead;
    float *v = state + isvf::block::kPictureHead;
    state[0] = isvf::block::kPictureLine;
    state[1] = (float)phase_;
    for (int i = 0; i < m; ++i) v[i] = std::clamp(depth_ * wave((double)i / m), -1.f, 1.f);
    return n;
}

ISVF_BLOCK(Wobble)
