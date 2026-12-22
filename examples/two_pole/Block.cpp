// SPDX-License-Identifier: MPL-2.0
#include "Block.h"
#include <algorithm>
#include <cmath>
#include <complex>

namespace {
enum { CUTOFF, RESO, MODE, KEYTRACK, DRIVE }; // block.json's order
}

void TwoPole::reset(uint32_t) {
    for (int c = 0; c < 2; ++c) s1_[c] = s2_[c] = 0.f;
    fresh_ = true;
}

void TwoPole::control(const float *p, const float *m) {
    const float semis = (pitch_ - 60.f) * std::clamp(p[KEYTRACK] + m[KEYTRACK], 0.f, 1.f);
    const double fc = std::clamp((double)(p[CUTOFF] + m[CUTOFF]) * std::exp2(semis / 12.0), 20.0, 0.45 * sr_);
    gTo_ = (float)std::tan(3.141592653589793 * fc / sr_);
    kTo_ = 2.f - 1.9f * std::clamp(p[RESO] + m[RESO], 0.f, 1.f); // Q from 0.5 to 10: it rings, it never runs away
    drive_ = std::clamp(p[DRIVE] + m[DRIVE], 0.f, 1.f);
    mode_ = (int)p[MODE];
    if (fresh_) g_ = gTo_, k_ = kTo_, fresh_ = false;
}

void TwoPole::process(const float *const *in, float *const *out, int n) {
    const float dg = (gTo_ - g_) / (float)n, dk = (kTo_ - k_) / (float)n; // (glides over the control step)
    const float pre = 1.f + 3.f * drive_;
    for (int i = 0; i < n; ++i) {
        g_ += dg;
        k_ += dk;
        const float a1 = 1.f / (1.f + g_ * (g_ + k_)), a2 = g_ * a1, a3 = g_ * a2;
        for (int c = 0; c < 2; ++c) {
            float v0 = in ? in[c][i] : 0.f;
            if (drive_ > 0.f) v0 = std::tanh(pre * v0) / pre * (1.f + drive_);
            const float v3 = v0 - s2_[c];
            const float v1 = a1 * s1_[c] + a2 * v3, v2 = s2_[c] + a2 * s1_[c] + a3 * v3;
            s1_[c] = 2.f * v1 - s1_[c];
            s2_[c] = 2.f * v2 - s2_[c];
            out[c][i] = mode_ == 0 ? v2 : mode_ == 1 ? v1 : mode_ == 2 ? v0 - k_ * v1 - v2 : v0 - k_ * v1;
        }
    }
}

int TwoPole::picture(float *state, int n) const { // the response, 20 Hz .. 20 kHz, -48 .. +24 dB (isvf/Block.hpp: Picture)
    if (n < isvf::block::kPictureHead + 8) return 0;
    const int m = n - isvf::block::kPictureHead;
    float *v = state + isvf::block::kPictureHead;
    const double g = std::max((double)gTo_, 1e-6), k = kTo_;
    state[0] = isvf::block::kPictureFill;
    state[1] = (float)std::clamp(std::log(std::atan(g) * sr_ / 3.141592653589793 / 20.0) / std::log(1000.0), 0.0, 1.0);
    for (int i = 0; i < m; ++i) {
        const double f = 20.0 * std::pow(1000.0, (double)i / (m - 1));
        const double w = f < 0.49 * sr_ ? std::tan(3.141592653589793 * f / sr_) / g : 1e6; // (s = jw, as the filter warps it)
        const std::complex<double> s(0.0, w), d = s * s + k * s + 1.0;
        const std::complex<double> h = mode_ == 0 ? 1.0 / d : mode_ == 1 ? s / d : mode_ == 2 ? s * s / d : (s * s + 1.0) / d;
        v[i] = (float)std::clamp((20.0 * std::log10(std::abs(h) + 1e-9) + 48.0) / 72.0, 0.0, 1.0);
    }
    return n;
}

ISVF_BLOCK(TwoPole)
