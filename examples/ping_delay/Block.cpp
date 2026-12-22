// SPDX-License-Identifier: MPL-2.0
#include "Block.h"
#include <algorithm>
#include <cmath>

namespace {
enum { TIME, FEEDBACK, TONE, MIX }; // block.json's order
}

void PingDelay::prepare(double sampleRate, int, int) {
    sr_ = sampleRate;
    size_ = (int)std::ceil(sampleRate * 1.0) + 4; // a second, and room to read between samples
    for (auto &l : line_) l.assign((size_t)size_, 0.f);
}

void PingDelay::reset(uint32_t) {
    for (auto &l : line_) std::fill(l.begin(), l.end(), 0.f);
    lp_[0] = lp_[1] = 0.f;
    at_ = 0;
    fresh_ = true;
}

void PingDelay::control(const float *p, const float *m) {
    timeTo_ = (float)std::clamp((double)(p[TIME] + m[TIME]) * 0.001 * sr_, 1.0, (double)size_ - 3.0);
    fb_ = std::clamp(p[FEEDBACK] + m[FEEDBACK], 0.f, 0.9f);
    mix_ = std::clamp(p[MIX] + m[MIX], 0.f, 1.f);
    const double hz = 800.0 * std::exp2(4.5 * std::clamp(p[TONE] + m[TONE], 0.f, 1.f)); // 800 Hz .. 18 kHz
    damp_ = (float)(1.0 - std::exp(-6.283185307179586 * std::min(hz, 0.45 * sr_) / sr_));
    if (fresh_) time_ = timeTo_, fresh_ = false;
}

float PingDelay::read(int c, float delay) const {
    float pos = (float)at_ - delay;
    while (pos < 0.f) pos += (float)size_;
    const int i = (int)pos;
    const float f = pos - (float)i;
    const float a = line_[c][(size_t)i], b = line_[c][(size_t)((i + 1) % size_)];
    return a + f * (b - a);
}

void PingDelay::process(const float *const *in, float *const *out, int n) {
    const float dt = (timeTo_ - time_) / (float)n;
    for (int i = 0; i < n; ++i) {
        time_ += dt;
        const float l = in ? in[0][i] : 0.f, r = in ? in[1][i] : 0.f;
        const float wl = read(0, time_), wr = read(1, time_);
        lp_[0] += damp_ * (wl - lp_[0]);
        lp_[1] += damp_ * (wr - lp_[1]);
        line_[0][(size_t)at_] = 0.5f * (l + r) + fb_ * lp_[1]; // (the input starts on the left; each echo crosses over)
        line_[1][(size_t)at_] = fb_ * lp_[0];
        at_ = at_ + 1 == size_ ? 0 : at_ + 1;
        out[0][i] = l + mix_ * (wl - l);
        out[1][i] = r + mix_ * (wr - r);
    }
}

int PingDelay::picture(float *state, int n) const { // the echoes over eight times the delay: up left, down right
    if (n < isvf::block::kPictureHead + 8) return 0;
    const int m = n - isvf::block::kPictureHead;
    float *v = state + isvf::block::kPictureHead;
    state[0] = isvf::block::kPictureBars;
    state[1] = -1.f;
    std::fill(v, v + m, 0.f);
    const float keep = 0.55f + 0.45f * std::pow(damp_, 0.25f); // (what the tone leaves of each echo, as it looks)
    float a = 1.f;
    for (int k = 1; k <= 8; ++k, a *= fb_ * keep) {
        const int at = std::min(m - 1, (int)std::lround((double)k / 8.0 * (m - 1)));
        v[at] = k % 2 ? a : -a;
    }
    return n;
}

ISVF_BLOCK(PingDelay)
